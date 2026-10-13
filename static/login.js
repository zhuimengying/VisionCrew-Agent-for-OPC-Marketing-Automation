const TOKEN_KEY = "visioncrew_access_token";
const form = document.querySelector("#auth-form");
const registerButton = document.querySelector("#register-button");
const message = document.querySelector("#auth-message");

if (localStorage.getItem(TOKEN_KEY)) {
  window.location.replace("/");
}

async function authenticate(path) {
  const data = new FormData(form);
  message.textContent = "";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        username: data.get("username"),
        password: data.get("password"),
      }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || "认证失败");
    localStorage.setItem(TOKEN_KEY, body.access_token);
    window.location.replace("/");
  } catch (error) {
    message.textContent = String(error.message || error);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  authenticate("/api/auth/login");
});
registerButton.addEventListener("click", () => authenticate("/api/auth/register"));
