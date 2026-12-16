"use strict";
const field = document.querySelector("#filter");
const sections = [...document.querySelectorAll("main section")];
const links = [...document.querySelectorAll("#contents a")];
const language = document.querySelector("#language");
const target = language.getAttribute("href");
document.querySelector(".tools").hidden = false;
document.querySelector("#print").addEventListener("click", () => window.print());

function filter() {
  const term = field.value.trim().toLowerCase();
  sections.forEach((section, index) => {
    const match = section.textContent.toLowerCase().includes(term);
    section.hidden = !match;
    links[index].hidden = !match;
  });
  document.querySelector("#empty").hidden = sections.some(section => !section.hidden);
}

function activeSection() {
  const hash = location.hash;
  links.forEach(link => {
    if (hash === link.hash) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
  language.setAttribute("href", target + hash);
}

field.addEventListener("input", filter);
window.addEventListener("hashchange", activeSection);
activeSection();
