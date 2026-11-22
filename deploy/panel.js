"use strict";

if (document.body.dataset.game === "palimpsest") {
  attachGame((ticket) => {
    const wards = ticket.wards.map(({name, url}) => {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = url;
      link.textContent = name;
      item.append(link);
      return item;
    });
    byId("wards").replaceChildren(...wards);
    const lines = [];
    for (let start = 0; start < ticket.slots.length; start += 8) {
      lines.push(ticket.slots.slice(start, start + 8).join(" "));
    }
    byId("slots").textContent = lines.join("\n");
  });
} else {
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches("form[data-impression]") || !event.submitter) return;
    event.preventDefault();
    const archive = new FormData(form, event.submitter);
    form.querySelector("output").textContent = archive.getAll("mark").join(" ");
  });
}
