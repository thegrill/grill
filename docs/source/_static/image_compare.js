// Turns each ".. container:: image-compare" holding two images into a swipe comparison, labelled by the images' alt text.
document.addEventListener("DOMContentLoaded", () => {
  for (const container of document.querySelectorAll(".image-compare")) {
    const images = container.querySelectorAll("img");
    if (images.length !== 2) continue;
    const stage = document.createElement("div");
    stage.className = "image-compare-stage";
    images[0].before(stage);
    const slider = Object.assign(document.createElement("input"), {type: "range", min: 0, max: 100, step: "any", value: 50});
    slider.setAttribute("aria-label", `${images[0].alt} / ${images[1].alt}`);
    slider.addEventListener("input", () => stage.style.setProperty("--position", `${slider.value}%`));
    stage.append(...images, slider);
    for (const image of images) {  // when short of space, the label's start is ellipsized and its end (e.g. VIA_SVG=0) kept
      const end = image.alt.split("_").slice(-2).join("_");
      const label = Object.assign(document.createElement("span"), {className: "image-compare-label", title: image.alt});
      label.append(
        Object.assign(document.createElement("span"), {className: "start", textContent: image.alt.slice(0, -end.length)}),
        Object.assign(document.createElement("span"), {className: "end", textContent: end}),
      );
      stage.append(label);
    }
  }
});
