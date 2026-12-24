// One selected order per tab. Fetch lets us send the same auth headers as the cart.
const stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const stageLabels = {
  PLACED: "Order placed",
  ACCEPTED: "Restaurant accepted your order",
  PREPARING: "Your food is being prepared",
  OUT_FOR_DELIVERY: "Out for delivery",
  DELIVERED: "Order delivered",
  CANCELLED: "Order cancelled"
};
let tracker = null;

function stopTracking() {
  if (!tracker) return;
  tracker.controller.abort();
  clearTimeout(tracker.retry);
  tracker = null;
}

function tracking(order) {
  stopTracking();
  orderId = order.order_id;
  const job = {
    id: orderId, path: "orders/" + orderId, total: order.total,
    controller: new AbortController(), connection: element("span", "", "detail")
  };
  tracker = job;
  showStage(job, order.status);
  if (tracker === job) streamStatus(job);
}

function showStage(job, status) {
  if (tracker !== job || job.status === status) return;
  job.status = status;
  const finished = status === "DELIVERED" || status === "CANCELLED";
  const panel = byId("tracking");
  const title = element("div", "", "tracking-title");
  title.append(element("strong", "Order " + job.id.slice(0, 8)), element("b", "₹" + job.total));
  panel.replaceChildren(title);
  if (status !== "CANCELLED") {
    const progress = element("div", "", "tracking-steps");
    progress.setAttribute("aria-hidden", "true");
    stages.forEach((_, i) => progress.append(element("span", "", i <= stages.indexOf(status) ? "done" : "")));
    panel.append(progress);
  }
  panel.append(element("p", stageLabels[status]));
  if (!finished) panel.append(job.connection);
  if (status === "PLACED" || status === "ACCEPTED") {
    panel.append(button("Cancel order", async () => {
      const cancelled = await api(job.path + "/cancel", {});
      if (tracker === job) showStage(job, cancelled.status);
    }, "light"));
  }

  // Deduplicate snapshots on reconnect and explicit "track order" commands.
  const key = job.id + "/" + status;
  if (!log.querySelector('[data-update="' + key + '"]')) {
    const follow = log.scrollHeight - log.clientHeight - log.scrollTop < 64;
    const entry = element("div", "", "delivery-update");
    entry.dataset.update = key;
    entry.append(element("small", "ORDER " + job.id.slice(0, 8)), element("span", stageLabels[status]));
    log.append(entry);
    if (follow) scrollChat();
  }
  if (finished) stopTracking();
  if (finished || !byId("history").hidden) {
    loadHistory().catch(() => {
      if (orderId === job.id) byId("notice").textContent = "Open My orders to refresh your order history.";
    });
  }
}

async function streamStatus(job) {
  if (tracker !== job) return;
  const signal = job.controller.signal;
  job.connection.textContent = "Connecting…";
  try {
    const response = await fetch("/api/" + job.path + "/events", {
      headers: {...headers(), Accept:"text/event-stream"}, cache:"no-store", signal
    });
    if (signal.aborted) return;
    if ([401, 403, 404].includes(response.status)) return unavailable(job);
    if (!response.ok || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
      throw Error("Stream unavailable");
    }
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    while (!signal.aborted) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer = (buffer + value).replaceAll("\r\n", "\n");
      const frames = buffer.split("\n\n");
      buffer = frames.pop();
      for (const frame of frames) {
        if (signal.aborted) return;
        if (frame.startsWith("event: unavailable")) return unavailable(job);
        if (!frame.startsWith("event: status\n")) continue;
        const line = frame.split("\n").find(s => s.startsWith("data:"));
        const data = JSON.parse(line.slice(5));
        if (data.order_id !== job.id || !Object.hasOwn(stageLabels, data.status)) continue;
        job.connection.textContent = "Live updates";
        showStage(job, data.status);
      }
    }
  } catch (error) {
    if (signal.aborted) return;
  }
  if (tracker === job) {
    job.connection.textContent = "Reconnecting…";
    job.retry = setTimeout(() => streamStatus(job), 3000);
  }
}

function unavailable(job) {
  if (tracker !== job) return;
  stopTracking();
  byId("tracking").replaceChildren(element("p", "Tracking stopped. Refresh the page to check your session."));
}
