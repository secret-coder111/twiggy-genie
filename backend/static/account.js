// The server keeps the sign-in token in an HttpOnly cookie. This tab holds only
// a session marker. Test profiles still use a temporary in-memory bearer token.
const dialog = byId("profileDialog");
const form = byId("profileForm");
const diets = {veg:"Vegetarian", jain:"Jain", eggetarian:"Eggetarian", nonveg:"Non-vegetarian"};
let formMode;

function displayProfile() {
  const {city, diet, allergens, budget, address} = profile;
  byId("login").hidden = byId("join").hidden = byId("reset").hidden = !!account;
  byId("account").hidden = byId("logout").hidden = !account;
  byId("profileTitle").textContent = account ? "YOUR PROFILE" : "TEST PROFILE";
  byId("city").textContent = city;
  byId("location").textContent = city.toUpperCase() + "   /   PRACTICE ORDER";
  byId("address").textContent = address || "City centre";
  byId("prefs").textContent = diets[diet] + " · ₹" + budget + " budget";
  byId("avoid").textContent = allergens.length ?
    "Exclude " + allergens.map(a => a.replace("_"," ")).join(", ") : "No saved exclusions";
  byId("quickMeal").textContent = city === "Bengaluru" && diet === "veg" && budget >= 300 ?
    "Order a spicy Mysore dosa under ₹300 in 30 minutes" : "Show me something spicy";
  byId("filters").reset();
}

function openForm(mode) {
  if (busy || !profile) return;
  const editing = mode === "edit", login = mode === "login";
  formMode = mode;
  form.reset();
  byId("profileError").textContent = "";
  byId("dialogTitle").textContent = editing ? "Your preferences" : login ? "Welcome back" : "Create your account";
  byId("dialogIntro").textContent = editing ? (account?.email || "These settings apply to this test user only.") :
    login ? "Sign in to see your saved cart and order history." :
    "Review the preferences below. Your test cart and orders stay separate.";
  byId("credentials").hidden = byId("credentials").disabled = editing;
  byId("preferences").hidden = byId("preferences").disabled = login;
  form.elements.password.autocomplete = login ? "current-password" : "new-password";
  for (const field of ["city", "budget", "address", "diet"]) form.elements[field].value = profile[field];
  for (const box of form.querySelectorAll("input[name=allergens]")) {
    box.checked = profile.allergens.includes(box.value);
  }
  const clearing = editing && (currentCart.items.length > 0 ||
    Object.values(currentCart.rules).some(v => Array.isArray(v) ? v.length : v));
  byId("clearWarning").hidden = !clearing;
  form.elements.clear.required = !!clearing;
  byId("saveProfile").textContent = editing ? "Save preferences" : login ? "Sign in" : "Create account";
  byId("switchAuth").hidden = editing;
  byId("switchAuth").textContent = login ? "Create an account" : "Already registered? Sign in";
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  form.elements[editing ? "city" : "email"].focus({preventScroll:true});
}

function preferences(data) {
  const city = data.get("city"), address = data.get("address").trim();
  const updated = {city, address, diet:data.get("diet"), allergens:data.getAll("allergens").sort(),
    budget:Number(data.get("budget"))};
  if (formMode === "edit" && profile.city === city && profile.address === address) {
    updated.lat = profile.lat;
    updated.lng = profile.lng;
  }
  return updated;
}

async function saveProfile() {
  const data = new FormData(form);
  const save = byId("saveProfile");
  save.disabled = true;
  byId("profileError").textContent = "";
  try {
    if (formMode === "edit") {
      const next = preferences(data);
      if (Object.keys(next).every(k => JSON.stringify(next[k]) === JSON.stringify(profile[k]))) {
        dialog.close();
        return;
      }
      profile = await api("profile", next, "PUT");
      dialog.close();
      forgetPreview();
      welcome.querySelector("#usual").hidden = welcome.querySelector("#previous").hidden = true;
      log.replaceChildren(welcome);
      byId("message").value = "";
      byId("results").replaceChildren();
      displayProfile();
      render(await api("cart"));
      showTab("ask");
      await loadHistory();
      byId("notice").textContent = "Preferences saved.";
    } else {
      const body = {email:data.get("email").trim(), password:data.get("password")};
      if (formMode === "register") body.profile = preferences(data);
      const session = await api("web/" + formMode, body);
      dialog.close();
      await start(session);
    }
  } finally {
    form.elements.password.value = "";
    save.disabled = false;
  }
}

let historyVersion = 0;
async function loadHistory() {
  const version = ++historyVersion;
  const owner = account || token;
  const history = await api("orders");
  if (owner !== (account || token) || version !== historyVersion) return history;
  const list = byId("orderList");
  list.replaceChildren();
  welcome.querySelector("#usual").hidden = !history.usual_id;
  welcome.querySelector("#previous").hidden = !history.latest_delivered_id ||
    history.latest_delivered_id === history.usual_id;
  if (!history.orders.length) {
    list.append(element("p", "No orders yet. Once you place a practice order, you can follow it here.", "empty"));
  }
  for (const order of history.orders) {
    const row = element("article", "", "past");
    const summary = element("div", "", "row");
    const status = order.status.replaceAll("_", " ").toLowerCase();
    const date = new Date(order.placed_at * 1000).toLocaleString("en-IN",
      {day:"numeric",month:"short",hour:"numeric",minute:"2-digit"});
    summary.append(element("strong", order.restaurant), element("b", "₹" + order.total));
    row.append(summary, element("p", order.items.map(d => d.quantity + " × " + d.name).join(", ")));
    const bottom = element("div", "", "row");
    const tags = [order.city, date, status];
    if (history.usual_id === order.order_id) tags.push("Your usual");
    if (history.latest_delivered_id === order.order_id) tags.push("Last delivery here");
    bottom.append(element("p", tags.filter(Boolean).join(" · "), "detail"));
    if (order.status === "DELIVERED") {
      if (order.city === profile.city) {
        bottom.append(button("Order again", async () => {
          showTab("ask");
          await sendMessage("Repeat this order", order.order_id);
        }, "light"));
      } else {
        bottom.append(element("span", "Unavailable in " + profile.city, "detail"));
      }
    } else if (order.status !== "CANCELLED") {
      bottom.append(button("Track order", async () => {
        showTab("ask");
        await sendMessage("Track order", order.order_id);
      }, "light"));
    }
    row.append(bottom);
    list.append(row);
  }
  return history;
}

byId("refreshOrders").onclick = () => perform(loadHistory);
byId("join").onclick = () => openForm("register");
byId("login").onclick = () => openForm("login");
byId("account").onclick = byId("editProfile").onclick = () => openForm("edit");
byId("closeDialog").onclick = () => { if (!busy) dialog.close(); };
byId("switchAuth").onclick = () => openForm(formMode === "login" ? "register" : "login");
dialog.oncancel = e => { if (busy) e.preventDefault(); };
dialog.onclose = () => form.reset();
form.onsubmit = event => { event.preventDefault(); perform(saveProfile); };
byId("logout").onclick = () => perform(async () => {
  await api("auth/logout", {});
  await start(null);
});
perform(async () => start(await api("web/session")));
