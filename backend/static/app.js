const byId = id => document.getElementById(id);
let token, account, profile, review, choiceId, orderId, currentCart, busy = false;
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
  byId("send").disabled = true;
  byId("notice").textContent = "";
  try { await action(); }
  catch (error) {
    const notice = byId(byId("profileDialog").open ? "profileError" : "notice");
    notice.textContent = error.message;
    notice.scrollIntoView({block:"nearest"});
  }
  finally { busy = false; byId("send").disabled = false; }
}
function headers() {
  const auth = account ? {"X-Twiggy-Session":account.session} : token ? {Authorization:"Bearer " + token} : {};
  return {"Content-Type":"application/json", "X-Twiggy-Web":"1", ...auth};
}
async function api(path, body, method = body ? "POST" : "GET") {
  const response = await fetch("/api/" + path, {
    method, headers: headers(), cache:"no-store",
    body: body && JSON.stringify(body)
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    if (response.status === 401 && !path.startsWith("web/")) throw Error("Your session changed. Refresh the page to continue.");
    if (path === "web/session" && response.status === 404) throw Error("This server needs an update. Restart Twiggy and open the new tab.");
    if (Array.isArray(detail)) throw Error(detail.map(e => e.loc.at(-1) + " · " + e.msg).join(" "));
    if (detail?.code === "OVER_BUDGET") throw Error("₹" + detail.total + " exceeds ₹" + detail.budget + ". Your cart is unchanged.");
    if (detail === "ONE_RESTAURANT_PER_CART") throw Error("Remove the current items before switching restaurants.");
    throw Error(typeof detail === "string" ? detail.replaceAll("_", " ") : "Check the input and try again.");
  }
  return data;
}
async function search() {
  const params = new URLSearchParams(new FormData(byId("filters")));
  for (const [key, value] of [...params]) if (!value.trim()) params.delete(key);
  const results = byId("results");
  results.replaceChildren();
  byId("count").textContent = "Finding dishes…";
  const {restaurants, unavailable_in, cuisine_cities} = await api("restaurants?" + params)
    .catch(error => { byId("count").textContent = "Search unavailable. Try again."; throw error; });
  let count = 0;
  for (const r of restaurants) for (const d of r.dishes) {
    const card = element("article", "", "dish");
    const info = element("div", "");
    info.append(element("small", r.name + "  ·  ★ " + r.rating + "  ·  " + r.cuisine),
      element("h3", d.name), element("p", d.eta_minutes + " min  ·  Spice " + d.spice_level +
      "/5  ·  " + (d.allergens.length ? "Contains " + d.allergens.join(", ") : "No listed allergens")));
    card.append(info, button("+ Add  ₹" + d.price, () => edit(d.id, 1, "add")));
    results.append(card);
    count++;
  }
  byId("count").textContent = count ? "Top matches (" + count + ")" : "No matches. Try a different filter.";
  if (unavailable_in) {
    const cuisine = params.get("cuisine") || "Desserts";
    byId("count").textContent = cuisine + " unavailable in " + unavailable_in;
    results.append(element("p", "Use Edit to choose a test city where this cuisine is available (" +
      cuisine_cities.join(", ") + ")."));
  }
}
async function edit(dish_id, quantity, mode = "set") {
  render(await api("cart", {dish_id, quantity:quantity || 1, mode:quantity ? mode : "remove",
    expected_revision: currentCart.revision}));
  forgetPreview();
}
function render(cart) {
  currentCart = cart;
  byId("filters").elements.max_price.placeholder = "Up to ₹" + cart.budget;
  const panel = byId("cart");
  byId("review").replaceChildren();
  byId("badge").textContent = cart.items.reduce((total, d) => total + d.quantity, 0);
  const rules = cart.rules;
  const details = [rules.budget && "Up to ₹" + cart.budget, rules.max_eta && rules.max_eta + " min",
    rules.diet, rules.allergens.length && "Exclude " + rules.allergens.join(", ")].filter(Boolean);
  byId("rules").textContent = details.length ? "This order · " + details.join(" · ") : "";
  panel.replaceChildren(element("p", cart.restaurant || "Your selections will appear here."));
  if (!cart.items.length) return;
  for (const item of cart.items) {
    const row = element("div", "", "row");
    const qty = element("div", "", "qty");
    qty.append(button("−", () => edit(item.id, item.quantity - 1), "light"),
      element("span", item.quantity), button("+", () => edit(item.id, item.quantity + 1), "light"));
    row.append(qty, element("b", "₹" + item.price * item.quantity));
    panel.append(element("h4", item.name), element("p", item.eta_minutes + " min · Spice " +
      item.spice_level + "/5 · " + (item.allergens.length ? "Contains " + item.allergens.join(", ") :
      "No listed allergens"), "detail"), row);
  }
  if (cart.issue) {
    panel.append(element("p", "Review your cart before checkout · " + cart.issue.replaceAll("_", " "), "warning"));
    return;
  }
  panel.append(button("Review order · ₹" + cart.total, async () => {
    if (!byId("chat").hidden) return sendMessage("Review order");
    forgetPreview();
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
async function start(signedIn) {
  stopTracking();
  forgetPreview();
  orderId = null;
  currentCart = null;
  profile = null;
  token = null;
  account = signedIn;
  showTab("ask");
  byId("filters").reset();
  byId("orderList").replaceChildren();
  byId("results").replaceChildren();
  byId("conversation").replaceChildren(welcome);
  byId("usual").hidden = byId("previous").hidden = true;
  byId("message").value = "";
  byId("review").replaceChildren();
  byId("cart").replaceChildren();
  for (const id of ["city","address","prefs","avoid","rules"]) byId(id).textContent = "";
  byId("badge").textContent = "0";
  byId("location").textContent = "PRACTICE ORDER";
  byId("dialogIntro").textContent = "";
  byId("tracking").replaceChildren();
  if (!account) token = (await api("eval/token", {city:"Bengaluru", diet:"veg", allergens:["peanut"], budget:600})).token;
  profile = await api("profile");
  displayProfile();
  const local = (await api("chat/mode")).mode === "local";
  byId("mode").textContent = local ? "Local mode" : "Gemini";
  byId("modeHint").textContent = local ? "Local mode uses simple commands. Try “make it two” or “swap for something less spicy”." :
    "Genie uses the catalogue and Gemini. Keep personal details out of chat.";
  render(await api("cart"));
  const {orders} = await loadHistory();
  const active = orders.find(o => !["DELIVERED","CANCELLED"].includes(o.status));
  if (active) tracking(active);
  else orderId = orders[0]?.order_id;
}
const welcome = document.querySelector(".welcome");
const log = byId("conversation");
const labels = {
  view_cart: "Checked cart", search_restaurants: "Searched restaurants", get_menu: "Checked menu",
  add_to_cart: "Updated cart", preview_order: "Reviewed order", place_order: "Checked approval",
  track_order: "Checked status", cancel_order: "Cancelled order", repeat_order: "Restored meal"
};
function forgetPreview() {
  review = null;
  choiceId = null;
  byId("actions").replaceChildren();
}
function scrollChat() { log.scrollTop = log.scrollHeight; }
function showReply(event) {
  if (event.source === "catalogue_fallback") {
    log.append(element("p", "Gemini is temporarily unavailable. I searched the menu directly.", "detail"));
  } else if (event.source === "catalogue" && event.choice_id) {
    log.append(element("p", "Top matches from the menu · Ranked by dish rating, then delivery time and price", "detail"));
  }
  log.append(element("p", event.reply, "bubble genie"));
  if (event.choice_id) {
    choiceId = event.choice_id;
    for (let i = 1; i <= event.choice_count; i++) {
      const label = "Option " + i;
      byId("actions").append(button(label, () => sendMessage(label), "light"));
    }
  }
  if (event.review) {
    review = event.review;
    byId("actions").append(
      button(review.extra_confirmation_id ? "Yes, confirm again" : "Yes, place order",
        () => sendMessage("Yes")), button("No, keep cart", () => sendMessage("No"), "light")
    );
  }
  if (event.order) tracking(event.order);
  scrollChat();
}
async function sendMessage(message, target = orderId) {
  if (!message.trim()) return;
  const payload = {message, review, choice_id: choiceId, order_id: target};
  forgetPreview();
  byId("review").replaceChildren();
  byId("message").value = "";
  welcome.remove();
  const trace = element("div", "", "trace");
  const thinking = element("p", "Checking…", "thinking");
  log.append(element("p", message, "bubble user"), trace, thinking);
  scrollChat();
  try {
    const res = await fetch("/api/chat", {method:"POST",
      headers: {...headers(), Accept:"application/x-ndjson"},
      body: JSON.stringify(payload)});
    if (!res.ok) throw Error("Chat unavailable. Refresh the page and check your session.");
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "", done = false;
    while (!done) {
      const chunk = await reader.read();
      done = chunk.done;
      buffer += chunk.value || "";
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.type === "tool") {
          const entry = element("span", event.ok ? "✓ " + labels[event.name] :
            "Blocked · " + event.name.replaceAll("_", " "));
          entry.title = event.name;
          trace.append(entry);
          scrollChat();
        } else if (event.type === "result") {
          thinking.remove();
          showReply(event);
        } else if (event.type === "delta") {
          if (thinking.classList.contains("thinking")) {
            thinking.className = "bubble genie";
            thinking.textContent = "";
            thinking.setAttribute("aria-busy", "true");
          }
          thinking.append(event.text);
          scrollChat();
        }
      }
    }
    if (thinking.isConnected) throw Error("Chat interrupted. Check your order before retrying.");
  } catch (error) {
    thinking.removeAttribute("aria-busy");
    thinking.textContent = error.message;
  } finally {
    render(await api("cart"));
    scrollChat();
  }
}
function showTab(tab) {
  for (const [id, section] of Object.entries({ask:"chat", browse:"catalogue", orders:"history"})) {
    byId(section).hidden = id !== tab;
    byId(id).setAttribute("aria-pressed", String(id === tab));
  }
  if (tab === "ask") scrollChat();
}
byId("ask").onclick = () => perform(() => showTab("ask"));
byId("browse").onclick = () => perform(async () => { showTab("browse"); await search(); });
byId("orders").onclick = () => perform(async () => { showTab("orders"); await loadHistory(); });
byId("composer").onsubmit = e => { e.preventDefault(); perform(() => sendMessage(byId("message").value)); };
document.querySelectorAll(".suggestions button").forEach(btn => {
  btn.onclick = () => perform(() => sendMessage(btn.textContent));
});
byId("filters").onsubmit = event => { event.preventDefault(); perform(search); };
byId("clearFilters").onclick = () => perform(async () => { byId("filters").reset(); await search(); });
byId("reset").onclick = () => perform(() => start(null));
