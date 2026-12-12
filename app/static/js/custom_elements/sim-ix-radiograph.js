const isVideo = (url) => /\.mp4(\?|$)/i.test(url || "");

customElements.define(
    "sim-ix-radiograph",
    class extends HTMLElement {
        constructor() {
            super();
        }
        connectedCallback() {
            if (this._pendingData) {
                this.deserialise(this._pendingData);
            }
        }
        serialise() {
            let media = this.querySelector("img, video");
            return { url: media?.getAttribute("src") };
        }
        deserialise(data) {
            if (!this.isConnected) {
                this._pendingData = data;
                return;
            }
            this.innerHTML = isVideo(data.url)
                ? `<video class="thumbnail" autoplay loop muted playsinline></video>`
                : `<img class="thumbnail">`;
            this.querySelector("img, video").setAttribute("src", data.url);
        }
    },
);
