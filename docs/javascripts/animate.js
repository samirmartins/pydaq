// Keep the small-screen poster in place. Its link opens the full animation.
function animate() {
  if (window.matchMedia("(max-width: 540px)").matches) return;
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
