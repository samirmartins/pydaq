// The first frame paints first and keeps the page fast; the animation replaces it after load.
function animate() {
  for (const image of document.querySelectorAll("img[data-animated]")) {
    image.src = image.dataset.animated;
  }
}

// The theme may run this script after the load event has already fired.
if (document.readyState === "complete") {
  animate();
} else {
  window.addEventListener("load", animate);
}
