(() => {
  const addButton = document.querySelector("#add-cookie");
  const rows = document.querySelector("#additional-cookie-rows");
  const template = document.querySelector("#additional-cookie-template");
  if (!addButton || !rows || !template) return;

  addButton.addEventListener("click", () => {
    const fragment = template.content.cloneNode(true);
    fragment.querySelector(".remove-cookie").addEventListener("click", (event) => {
      event.currentTarget.closest(".additional-cookie-row").remove();
    });
    rows.appendChild(fragment);
  });
})();
