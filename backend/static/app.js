const byId = id => document.getElementById(id);
let token, timer, busy = false;
function element(tag, value, cls = "") {
  const el = document.createElement(tag);
  el.textContent = value;
  el.className = cls;
  return el;
}
function button(title, action, cls) {
  const el = element("button", title, cls);
  el.type = "button";
  el.onclick = () => perform(action);
  return el;
}
async function perform(action) {
  if (busy) return;
  busy = true;
  byId("notice").textContent = "";
  try { await action(); }
  catch (error) { byId("notice").textContent = error.message; }
  finally { busy = false; }
}
async function api(path, body) {
  const response = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: {"Content-Type":"application/json", ...(token ? {Authorization:"Bearer " + token} : {})},
    body: body && JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    if (detail?.code === "OVER_BUDGET") throw Error("₹" + detail.total + " exceeds ₹" + detail.budget + ". Your cart is unchanged.");
    if (detail === "ONE_RESTAURANT_PER_CART") throw Error("Remove the current items before switching restaurants.");
    throw Error(typeof detail === "string" ? detail.replaceAll("_", " ") : "Check the input and try again.");
  }
  return data;
}
async function search() {
  const params = new URLSearchParams(new FormData(byId("filters")));
  const {restaurants} = await api("restaurants?" + params);
  const results = byId("results");
  results.replaceChildren();
  let count = 0;
  for (const r of restaurants) for (const d of r.dishes) {
    const card = element("article", "", "dish");
    const info = element("div", "");
    info.append(element("small", r.name + "  ·  ★ " + r.rating),
      element("h3", d.name), element("p", d.eta_minutes + " min  ·  Spice " + d.spice_level +
      "/5  ·  " + (d.allergens.length ? "Contains " + d.allergens.join(", ") : "No listed allergens")));
    card.append(info, button("+ Add  ₹" + d.price, () => edit(d.id, 1, "add")));
    results.append(card);
    count++;
  }
  byId("count").textContent = count ? "Top matches (" + count + ")" : "No matches. Try a different filter.";
}
async function edit(dish_id, quantity, mode = "set") {
  render(await api("cart", {dish_id, quantity:quantity || 1, mode:quantity ? mode : "remove"}));
}
function render(cart) {
  const panel = byId("cart");
  byId("review").replaceChildren();
  panel.replaceChildren(element("p", cart.restaurant || "Choose a dish to get started."));
  if (!cart.items.length) return;
  for (const item of cart.items) {
    const row = element("div", "", "row");
    const qty = element("div", "", "qty");
    qty.append(button("−", () => edit(item.id, item.quantity - 1), "light"),
      element("span", item.quantity), button("+", () => edit(item.id, item.quantity + 1), "light"));
    row.append(qty, element("b", "₹" + item.price * item.quantity));
    panel.append(element("h4", item.name), row);
  }
  panel.append(button("Review order · ₹" + cart.total, async () => {
    const p = await api("orders/preview", {});
    const review = byId("review");
    review.replaceChildren(element("strong", "Confirm this order?"),
      element("p", p.items.map(d => d.quantity + " × " + d.name).join(", ")),
      element("p", p.address + " · " + p.eta_minutes + " min · ₹" + p.total),
      button("Yes, place order", () => place({confirmation_id:p.confirmation_id})));
  }));
}
async function place(approval) {
  const order = await api("orders", approval);
  if (order.extra_confirmation_id) {
    byId("review").replaceChildren(button("Confirm again · ₹" + order.total, () =>
      place({...approval, extra_confirmation_id:order.extra_confirmation_id})));
    return;
  }
  render(await api("cart"));
  tracking(order);
}
function tracking(order) {
  clearTimeout(timer);
  const panel = byId("tracking"), path = "orders/" + order.order_id;
  panel.replaceChildren(element("strong", "Order " + order.order_id.slice(0,8)),
    element("p", order.status.replaceAll("_", " ") + " · ₹" + order.total));
  if (["PLACED","ACCEPTED"].includes(order.status)) {
    panel.append(button("Cancel order", async () => tracking(await api(path + "/cancel", {})), "light"));
  }
  if (!["DELIVERED","CANCELLED"].includes(order.status)) {
    timer = setTimeout(() => {
      if (busy) tracking(order);
      else perform(async () => tracking(await api(path)));
    }, 3000);
  }
}
async function start() {
  clearTimeout(timer);
  byId("tracking").replaceChildren();
  token = (await api("eval/token", {city:"Bengaluru", diet:"veg", allergens:["peanut"], budget:600})).token;
  render(await api("cart"));
  await search();
}
byId("filters").onsubmit = event => { event.preventDefault(); perform(search); };
byId("reset").onclick = () => perform(start);
perform(start);
