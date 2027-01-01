// Keep the small-screen poster in place. Its link opens the full animation.
function animate() {
  if (!window.matchMedia("(max-width: 540px)").matches) {
    for (const image of document.querySelectorAll("img[data-animated]")) {
      image.src = image.dataset.animated;
    }
  }
  for (const link of document.querySelectorAll('a.md-tabs__link[href="/virtual-lab/"], a.md-nav__link[href="/virtual-lab/"]')) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
}

// The theme may run this script after the load event has already fired.
if (document.readyState === "complete") {
  animate();
} else {
  window.addEventListener("load", animate);
}
