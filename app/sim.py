def make_app(config_overrides=None):
    import json
    import os
    import time

    import segno
    import webassets
    from flask import Flask, Response, abort, redirect, render_template, request, url_for
    from flask_assets import Environment
    from flask_caching import Cache
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
    from flask_socketio import SocketIO, emit, join_room
    from pydantic import ValidationError
    from werkzeug.exceptions import HTTPException
    from werkzeug.middleware.proxy_fix import ProxyFix

    import app.lib.model as model
    from app.lib import cpr as cpr_lib
    from app.lib import custom_jinja_tools, room_helpers
    from app.lib.custom_webassets_filters import ESBuildFilter
    from app.lib.model import DEFAULT_DATA, DEMO_DATA, SimStateMessage, SimStateModel
    #    _____      __
    #   / ___/___  / /___  ______
    #   \__ \/ _ \/ __/ / / / __ \
    #  ___/ /  __/ /_/ /_/ / /_/ /
    # /____/\___/\__/\__,_/ .___/
    #                    /_/

    # flask
    app = Flask(__name__)

    # env config
    app.config.update(
        SECRET_KEY=os.environ.get("SIM_SECRETKEY"),
        SIM_ROOM_STORE=os.environ.get("SIM_ROOM_STORE"),
        RATELIMIT_ENABLED=os.environ.get("RATELIMIT_ENABLED", "") != "0",
        # days of inactivity before a sim room is deleted (0 = keep forever)
        SIM_ROOM_TTL_DAYS=float(os.environ.get("SIM_ROOM_TTL_DAYS", "30")),
        # number of reverse proxies in front of the app (trusts X-Forwarded-For)
        SIM_PROXY_HOPS=int(os.environ.get("SIM_PROXY_HOPS", "0")),
        # public hostname shown in "join at ..." hints (never taken from the Host header)
        SIM_PUBLIC_HOST=os.environ.get("SIM_PUBLIC_HOST", ""),
        # how long the monitor "analyses" the rhythm after Analyse is pressed
        SIM_CPR_ANALYSE_SECONDS=3.0,
    )
    if config_overrides:
        app.config.update(config_overrides)
    if not app.config.get("SIM_ROOM_STORE"):
        raise RuntimeError("SIM_ROOM_STORE must be set")
    os.makedirs(app.config["SIM_ROOM_STORE"], exist_ok=True)

    # correct client IPs for rate limiting when behind a reverse proxy
    if app.config["SIM_PROXY_HOPS"] > 0:
        hops = app.config["SIM_PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    # socketio
    socketio = SocketIO(app)

    # flask-assets
    assets = Environment(app)
    webassets.filter.register_filter(ESBuildFilter)
    if app.debug:
        assets.cache = False
        assets.manifest = False
        app.config.update(TEMPLATES_AUTO_RELOAD=True)

    # flask-limiter
    app.limiter = Limiter(
        get_remote_address,
        app=app,
        default_limits=["1000 per day"],
        storage_uri="memory://",
    )
    default_error_message = "Rate limit exceeded. Please try again later."
    limit_fast = app.limiter.shared_limit(
        "5/second;50/minute;1000/day",
        scope="simrooms",
        error_message=default_error_message,
    )
    limit_slow = app.limiter.shared_limit(
        "1/second;5/minute;100/day",
        scope="simrooms",
        error_message=default_error_message,
    )

    # flask-cache
    cache_config = {"CACHE_TYPE": "SimpleCache", "CACHE_DEFAULT_TIMEOUT": 300}
    if app.debug:
        cache_config["CACHE_TYPE"] = "null"  # disables caching globally
    cache = Cache(app, config=cache_config)

    #     ____              __
    #    / __ \____  __  __/ /____  _____
    #   / /_/ / __ \/ / / / __/ _ \/ ___/
    #  / _, _/ /_/ / /_/ / /_/  __(__  )
    # /_/ |_|\____/\__,_/\__/\___/____/

    def require_room(sim_room_id: str) -> str:
        """Normalise a SimCode and abort unless it is valid and the room exists."""
        sim_room_id = room_helpers.normalise_room_id(sim_room_id)
        if not room_helpers.is_valid_room_id(sim_room_id):
            abort(400, "Invalid SimCode.")
        if not room_helpers.sim_room_exists(sim_room_id):
            abort(404, "This sim room does not exist.")
        return sim_room_id

    @app.route("/healthz")
    @app.limiter.exempt
    def healthz():
        return "ok", 200, {"Cache-Control": "no-store"}

    @app.route("/")
    @limit_fast
    @cache.cached(timeout=600)
    def index():
        data = {}
        data["demo"] = True
        data["title"] = "Simulation Monitor"
        data["initial_states"] = DEMO_DATA
        data["monitor_html"] = render_template("sim_views/sim_monitor.html", data=data)
        data["controller_html"] = render_template(
            "sim_views/sim_controller.html", data=data
        )
        data["demo"] = False
        return render_template("pages/homepage.html", data=data)

    @app.route("/new")
    @limit_slow
    def sim_new():
        sim_room_id = room_helpers.open_sim_room()
        return redirect(url_for("sim_monitor", sim_room_id=sim_room_id))

    @app.route("/connect", methods=["GET", "POST"])
    @limit_slow
    @cache.cached(timeout=600, unless=lambda: request.method != "GET")
    def sim_connect():
        if request.method == "GET":
            # Assemable page data
            data = {}
            data["title"] = "Simulation Monitor - Connect"
            return render_template("sim_views/sim_connect.html", data=data)
        elif request.method == "POST":
            sim_room_id = request.form.get("simcode") or ""
            sim_room_id = room_helpers.normalise_room_id(sim_room_id)

            if room_helpers.sim_room_exists(sim_room_id):
                return redirect(url_for("sim_controller", sim_room_id=sim_room_id))
            else:
                abort(404, "This sim room does not exist.")

    @app.route("/sim/<string:sim_room_id>")
    @limit_fast
    def sim_index(sim_room_id):
        sim_room_id = require_room(sim_room_id)

        # Assemable page data
        data = {}
        data["title"] = f"Sim Room ({sim_room_id})"
        data["sim_room_id"] = sim_room_id

        return render_template("sim_views/sim_index.html", data=data)

    @app.route("/sim/<string:sim_room_id>/log")
    @limit_fast
    def sim_log(sim_room_id):
        sim_room_id = require_room(sim_room_id)
        text = room_helpers.render_log_markdown(
            sim_room_id, room_helpers.read_log(sim_room_id)
        )
        return Response(
            text,
            mimetype="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="sim-{sim_room_id}-log.md"',
                "Cache-Control": "no-store",
            },
        )

    @app.route("/preset/validate", methods=["POST"])
    @limit_fast
    def preset_validate():
        """Check a preset's state against the same model the server uses for sim updates."""
        payload = request.get_json(silent=True)
        state = payload.get("state") if isinstance(payload, dict) else None
        if not isinstance(state, dict):
            return {"ok": False, "error": "The file does not contain a scenario state."}, 400
        try:
            SimStateModel.model_validate(state)
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "state"
            return {"ok": False, "error": f"Invalid value for {where}: {first['msg']}"}, 400
        return {"ok": True}

    @app.route("/sim/<string:sim_room_id>/monitor")
    @limit_fast
    @cache.cached(timeout=5)
    def sim_monitor(sim_room_id):
        sim_room_id = require_room(sim_room_id)

        data = {}
        data["fouc_suppressed"] = True
        data["sim_room_id"] = sim_room_id
        data["title"] = f"Monitor ({sim_room_id.upper()})"

        # get existing data (if available)
        data["initial_states"] = {}
        try:
            existing_data = room_helpers.get_sim_room_data(sim_room_id)
            data["initial_states"] = existing_data.model_dump(mode="json")
        except Exception:
            app.logger.error(
                f"Unable to pull last-known state for sim room {sim_room_id}"
            )
            data["initial_states"] = DEFAULT_DATA

        return render_template("sim_views/sim_monitor.html", data=data)

    @app.route("/sim/<string:sim_room_id>/controller")
    @limit_fast
    @cache.cached(timeout=5)
    def sim_controller(sim_room_id):
        sim_room_id = require_room(sim_room_id)

        data = {}
        data["fouc_suppressed"] = True
        data["sim_room_id"] = sim_room_id
        data["title"] = f"Controller ({sim_room_id.upper()})"
        data["default_states"] = DEFAULT_DATA

        # get existing data (if available)
        data["initial_states"] = {}
        try:
            existing_data = room_helpers.get_sim_room_data(sim_room_id)
            data["initial_states"] = existing_data.model_dump(mode="json")
        except Exception:
            app.logger.error(
                f"Unable to pull last-known state for sim room {sim_room_id}"
            )
            data["initial_states"] = DEFAULT_DATA

        return render_template(
            "sim_views/sim_controller.html",
            data=data,
        )

    if app.debug:

        @app.route("/wavedesign")
        def wave_test_rig():
            return render_template("pages/wavedesign.html")

        @app.route("/wavetiming")
        def new_wavemaker():
            return render_template("pages/wavetiming.html")

    @app.errorhandler(HTTPException)
    def handle_error(error):
        # override default 404 message
        if error.code == 404:
            error.description = "Not found."

        data = {"error": error, "title": f"Sim Error {error.code}"}

        # return generic error template
        return render_template("pages/error.html", data=data), error.code

    #    _____            __        __
    #   / ___/____  _____/ /_____  / /______
    #   \__ \/ __ \/ ___/ //_/ _ \/ __/ ___/
    #  ___/ / /_/ / /__/ ,< /  __/ /_(__  )
    # /____/\____/\___/_/|_|\___/\__/____/

    def parse_room_message(data):
        """Parse a JSON socket payload. Returns (payload, room_id) or (None, None)."""
        try:
            payload = json.loads(data)
            sim_room_id = room_helpers.normalise_room_id(payload["sim_room_id"])
        except (TypeError, ValueError, KeyError, AttributeError):
            app.logger.warning("🚨 SocketIO got a malformed payload. Passing.")
            return None, None
        if not room_helpers.sim_room_exists(sim_room_id):
            app.logger.info("🚨 SocketIO message for a non-existent sim room. Passing.")
            return None, None
        return payload, sim_room_id

    @socketio.on("connect")
    def handle_connect(auth):
        sim_room_id = auth.get("sim_room_id") if isinstance(auth, dict) else None
        if not room_helpers.sim_room_exists(sim_room_id):
            app.logger.info("🚨 SocketIO connect rejected: bad or unknown sim room.")
            return False
        sim_room_id = room_helpers.normalise_room_id(sim_room_id)
        join_room(sim_room_id)

        app.logger.info(
            f"🚨 SocketIO fired the 'connect' event. Client was added to room {sim_room_id}"
        )

    # routine parameter updates
    @socketio.on("sim-update")
    def handle_sim_update(data):
        # json_data = json.loads(data)
        # sim_room_id = json_data["sim_room_id"]
        # sim_room_id = room_helpers.normalise_room_id(sim_room_id)
        try:
            msg = SimStateMessage.model_validate_json(data)
        except ValidationError as e:
            app.logger.warning(
                f"🚨 SocketIO got invalid sim data. Passing. Details: {e}"
            )
            return
        sim_room_id = msg.sim_room_id

        # Only send an update if the sim room exists
        if room_helpers.sim_room_exists(sim_room_id):
            new_state = msg.updates.model_dump(mode="json")
            try:
                old_state = room_helpers.get_sim_room_data(sim_room_id).model_dump(
                    mode="json"
                )
            except Exception:  # new (empty) room: compare against the defaults
                old_state = DEFAULT_DATA
            changes = room_helpers.diff_states(old_state, new_state)
            room_helpers.update_sim_room_data_by_id(sim_room_id, msg.updates)
            if changes:
                room_helpers.append_log_event(sim_room_id, "update", {"changes": changes})
            emit("sim-update", data, to=sim_room_id)
            app.logger.info(f"Relayed sim-update to room {sim_room_id}: {repr(msg)}")
        else:
            app.logger.info(
                "🚨 SocketIO received a `sim-update` for a non-exitent sim room. Passing."
            )

    # CPR / defibrillator view: its own record, shared by every monitor in the room
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def _cpr_payload(record: dict) -> dict:
        return {**record, "server_now": _now_ms()}

    def _cpr_broadcast(sim_room_id: str, record: dict):
        room_helpers.write_cpr(sim_room_id, record)
        socketio.emit("sim-cpr-state", _cpr_payload(record), to=sim_room_id)

    def _current_rhythm(sim_room_id: str) -> str:
        try:
            state = room_helpers.get_sim_room_data(sim_room_id).model_dump(mode="json")
        except Exception:
            state = DEFAULT_DATA
        return cpr_lib.current_rhythm(state)

    @socketio.on("sim-cpr-get")
    def handle_cpr_get(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        emit("sim-cpr-state", _cpr_payload(room_helpers.read_cpr(sim_room_id)))

    @socketio.on("sim-cpr-view")
    def handle_cpr_view(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        view = payload.get("view")
        if view not in cpr_lib.VIEWS:
            return
        before = room_helpers.read_cpr(sim_room_id)
        record = cpr_lib.set_view(before, view, _now_ms())
        if record is before:
            return
        _cpr_broadcast(sim_room_id, record)
        room_helpers.append_log_event(sim_room_id, "cpr_view", {"view": view})

    @socketio.on("sim-cpr-energy")
    def handle_cpr_energy(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        try:
            energy = int(payload.get("energy"))
        except (TypeError, ValueError):
            return
        before = room_helpers.read_cpr(sim_room_id)
        record = cpr_lib.set_energy(before, energy)
        if record != before:
            _cpr_broadcast(sim_room_id, record)

    @socketio.on("sim-cpr-analyse")
    def handle_cpr_analyse(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        record = cpr_lib.start_analysis(room_helpers.read_cpr(sim_room_id), _now_ms())
        if record is None:
            return
        _cpr_broadcast(sim_room_id, record)

        def finish():
            socketio.sleep(app.config["SIM_CPR_ANALYSE_SECONDS"])
            with app.app_context():
                done = cpr_lib.finish_analysis(
                    room_helpers.read_cpr(sim_room_id),
                    _current_rhythm(sim_room_id),
                    _now_ms(),
                )
                if done is None:  # left CPR mode or reset meanwhile
                    return
                _cpr_broadcast(sim_room_id, done)
                room_helpers.append_log_event(
                    sim_room_id, "cpr_analyse", {"result": done["analysis"]}
                )

        socketio.start_background_task(finish)

    @socketio.on("sim-cpr-shock")
    def handle_cpr_shock(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        record = cpr_lib.deliver_shock(room_helpers.read_cpr(sim_room_id), _now_ms())
        if record is None:
            return
        _cpr_broadcast(sim_room_id, record)
        room_helpers.append_log_event(
            sim_room_id,
            "cpr_shock",
            {"energy": record["energy"], "count": record["shocks"]},
        )

    @socketio.on("sim-cpr-reset")
    def handle_cpr_reset(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        _cpr_broadcast(sim_room_id, cpr_lib.default_record())
        room_helpers.append_log_event(sim_room_id, "cpr_reset")

    @socketio.on("sim-run-nibp")
    def handle_sim_run_nibp(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        room_helpers.append_log_event(sim_room_id, "nibp_run")
        emit("sim-run-nibp", data, to=sim_room_id)

    @socketio.on("sim-nibp-state-update")
    def handle_sim_nibp_state_update(data):
        payload, sim_room_id = parse_room_message(data)
        if payload is None:
            return
        room_helpers.append_log_event(
            sim_room_id,
            "nibp_auto",
            {"on": str(payload.get("nibp_auto_cycling")).lower() == "true"},
        )
        emit("sim-nibp-state-update", data, to=sim_room_id, include_self=False)
        app.logger.info(
            f"Relayed sim-nibp-state-update to room {sim_room_id}: {repr(payload)}"
        )

    #     __  __     __                   __  ___     __  __              __
    #    / / / /__  / /___  ___  _____   /  |/  /__  / /_/ /_  ____  ____/ /____
    #   / /_/ / _ \/ / __ \/ _ \/ ___/  / /|_/ / _ \/ __/ __ \/ __ \/ __  / ___/
    #  / __  /  __/ / /_/ /  __/ /     / /  / /  __/ /_/ / / / /_/ / /_/ (__  )
    # /_/ /_/\___/_/ .___/\___/_/     /_/  /_/\___/\__/_/ /_/\____/\__,_/____/
    #             /_/

    @cache.memoize(timeout=600)
    def generate_qrcode(url):
        qrcode = segno.make(url)
        return qrcode.svg_data_uri(scale=10, dark="black", border=0)

    @app.context_processor
    def add_jinja2_helpers():
        return dict(
            qrcode=generate_qrcode,
            value_autoselect=custom_jinja_tools.value_autoselect,
            enabled=custom_jinja_tools.enabled,
            checked=custom_jinja_tools.checked,
            static_include=custom_jinja_tools.static_include,
            model=model,
            public_host=app.config["SIM_PUBLIC_HOST"],
        )

    return app
