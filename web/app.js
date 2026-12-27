const authPanel = document.querySelector("#auth");
const appPanel = document.querySelector("#app");
const authError = document.querySelector("#auth-error");
const messagesEl = document.querySelector("#messages");
let token = localStorage.getItem("twiggy_token");
let history = [];

function headers() {
  return { "Content-Type": "application/json", Authorization: `Bearer ${token}` };
}
async function request(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Request failed");
  return data;
}
function setAuthenticated(value) {
  authPanel.classList.toggle("hidden", value);
  appPanel.classList.toggle("hidden", !value);
  if (value) refreshCart();
}
function addBubble(text, who, trace = "") {
  const bubble = document.createElement("div");
  bubble.className = `bubble ${who}`;
  if (trace) {
    const label = document.createElement("span");
    label.className = "trace";
    label.textContent = trace;
    bubble.append(label);
  }
  bubble.append(document.createTextNode(text));
  messagesEl.append(bubble);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return bubble;
}
async function refreshCart() {
  if (!token) return;
  try {
    const cart = await request("/api/cart", { headers: headers() });
    const host = document.querySelector("#cart-items");
    host.replaceChildren();
    if (!cart.items.length) {
      const empty = document.createElement("p");
      empty.className = "muted empty";
      empty.textContent = "Your cart is waiting for something delicious.";
      host.append(empty);
    }
    for (const item of cart.items) {
      const row = document.createElement("div");
      row.className = "cart-item";
      const name = document.createElement("span");
      name.textContent = `${item.quantity} × ${item.name}`;
      const restaurant = document.createElement("small");
      restaurant.textContent = item.restaurant_name;
      name.append(restaurant);
      const price = document.createElement("strong");
      price.textContent = `₹${item.line_total}`;
      row.append(name, price);
      host.append(row);
    }
    document.querySelector("#cart-total").textContent = `₹${cart.total}`;
    const orders = await request("/api/orders", { headers: headers() });
    document.querySelector("#order-status").textContent = orders.orders.length
      ? `Latest order: ${orders.orders[0].status} · ${orders.orders[0].id}` : "";
  } catch (error) {
    console.error(error);
  }
}
document.querySelector("#signup").addEventListener("submit", async event => {
  event.preventDefault();
  authError.textContent = "";
  const form = new FormData(event.currentTarget);
  const data = Object.fromEntries(form.entries());
  data.budget = Number(data.budget);
  data.allergens = data.allergens.split(",").map(value => value.trim()).filter(Boolean);
  try {
    const result = await request("/api/auth/signup", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
    });
    token = result.token;
    localStorage.setItem("twiggy_token", token);
    setAuthenticated(true);
  } catch (error) { authError.textContent = error.message; }
});
document.querySelector("#show-login").addEventListener("click", async () => {
  const email = prompt("Your account email");
  if (!email) return;
  const password = prompt("Your password");
  if (!password) return;
  try {
    const result = await request("/api/auth/login", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password })
    });
    token = result.token;
    localStorage.setItem("twiggy_token", token);
    setAuthenticated(true);
  } catch (error) { authError.textContent = error.message; }
});
document.querySelector("#logout").addEventListener("click", () => {
  token = null;
  history = [];
  localStorage.removeItem("twiggy_token");
  setAuthenticated(false);
});
document.querySelectorAll(".suggestions button").forEach(button => button.addEventListener("click", () => {
  document.querySelector("#chat-input").value = button.textContent;
  document.querySelector("#chat-input").focus();
}));
document.querySelector("#chat-form").addEventListener("submit", async event => {
  event.preventDefault();
  const input = document.querySelector("#chat-input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  addBubble(text, "user");
  history.push({ role: "user", content: text });
  const replyBubble = addBubble("", "genie");
  let reply = "";
  const turnTraces = [];
  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST", headers: headers(), body: JSON.stringify({ messages: history })
    });
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || "Genie request failed");
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop();
      for (const eventText of events) {
        const eventName = eventText.match(/^event: (.+)$/m)?.[1];
        const payload = eventText.match(/^data: (.+)$/m)?.[1];
        if (!payload) continue;
        const data = JSON.parse(payload);
        if (eventName === "tool_call") {
          turnTraces.push(data);
          const label = `${data.tool} · ${JSON.stringify(data.result).slice(0, 130)}`;
          const trace = document.createElement("span");
          trace.className = "trace";
          trace.textContent = label;
          replyBubble.prepend(trace);
        } else if (eventName === "error") {
          throw new Error(data.message);
        } else if (eventName === "token") {
          reply += data;
          replyBubble.append(document.createTextNode(data));
          messagesEl.scrollTop = messagesEl.scrollHeight;
        }
      }
    }
    const context = turnTraces.map(item =>
      `${item.tool} result: ${JSON.stringify(item.result)}`
    ).join("\n");
    history.push({ role: "assistant", content: `${context}\n${reply}` });
    refreshCart();
  } catch (error) {
    replyBubble.textContent = error.message;
    replyBubble.classList.add("error");
  }
});
setAuthenticated(Boolean(token));
setInterval(refreshCart, 5000);
