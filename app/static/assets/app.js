const regions = {
  in: {
    name: "India",
    shortName: "India",
    currency: "INR",
    symbol: "₹",
    locale: "en-IN",
    phoneCode: "+91",
    phoneExample: "98765 43210",
    image: "/assets/images/india-family.jpg",
    imageAlt: "Parents and child sharing a cheerful moment beside their car in India.",
    headline: "A little help for a big next step.",
    intro: "From a new beginning to a long-held plan, start with a loan request that feels clear and considered.",
    detail: "Made for your next chapter",
    color: "saffron",
  },
  us: {
    name: "the United States",
    shortName: "United States",
    currency: "USD",
    symbol: "$",
    locale: "en-US",
    phoneCode: "+1",
    phoneExample: "555 123 4567",
    image: "/assets/images/us-family.jpg",
    imageAlt: "A father carrying his son as his family shares a sunny moment outdoors.",
    headline: "Make room for what comes next.",
    intro: "A new project, a fresh start, or something in between. Take a clear first step toward the plans that matter.",
    detail: "A simpler place to begin",
    color: "blue",
  },
  uk: {
    name: "the United Kingdom",
    shortName: "United Kingdom",
    currency: "GBP",
    symbol: "£",
    locale: "en-GB",
    phoneCode: "+44",
    phoneExample: "7700 900123",
    image: "/assets/images/uk-family.jpg",
    imageAlt: "A family enjoying a view of Big Ben from the riverside in London.",
    headline: "Your next chapter starts here.",
    intro: "Whatever you're working towards, get your loan request off to a thoughtful, straightforward start.",
    detail: "A clear step, at your pace",
    color: "lilac",
  },
};

const app = document.querySelector("#app");
const accountLink = document.querySelector("#account-link");
const countrySelect = document.querySelector("#country-select");
const segments = window.location.pathname.split("/").filter(Boolean);
const regionCode = segments[0] && regions[segments[0]] ? segments[0] : null;
const region = regionCode ? regions[regionCode] : null;
const page = segments.length === 0 ? "home" : segments[1] || "country";
const currencyLocales = { INR: "en-IN", USD: "en-US", GBP: "en-GB" };

countrySelect.value = regionCode ? `/${regionCode}` : "";
countrySelect.addEventListener("change", () => {
  if (countrySelect.value) window.location.assign(countrySelect.value);
});

function formatAmount(amount, currency) {
  return new Intl.NumberFormat(currencyLocales[currency] || "en-US", {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(Number(amount));
}

function formatAmountForRegion(amount) {
  return new Intl.NumberFormat(region.locale, {
    style: "currency",
    currency: region.currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(Number(amount));
}

function setAccountLink(signedIn) {
  accountLink.hidden = !regionCode;
  if (!regionCode) return;

  const destination = `/${regionCode}/login`;
  accountLink.href = signedIn && regionCode ? `/${regionCode}/loan-details` : destination;
  accountLink.innerHTML = signedIn && regionCode
    ? 'My application <span aria-hidden="true">↗</span>'
    : 'Sign in <span aria-hidden="true">↗</span>';
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    if (!response.ok) throw new Error("Something went wrong. Please try again.");
  }
  if (!response.ok) {
    const detail = payload.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg).join(" ")
      : detail || "Something went wrong. Please try again.";
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function escapeText(value) {
  const node = document.createElement("span");
  node.textContent = value;
  return node.innerHTML;
}

function homeView() {
  return `
    <section class="home-hero">
      <div class="home-copy">
        <p class="eyebrow"><span class="eyebrow-dot"></span> A better way to begin</p>
        <h1>Big plans.<br><span>A clearer first step.</span></h1>
        <p class="hero-description">Life moves forward one decision at a time. Make your next one with a loan request that feels simple, thoughtful, and made for you.</p>
        <a class="button button-primary" href="#countries">Find your country <span aria-hidden="true">↓</span></a>
        <div class="hero-footnote"><span class="check-mark">✓</span> A quick, secure way to get started</div>
      </div>
      <div class="home-visual">
        <div class="hero-image-frame">
          <div class="hero-photo-collage" role="img" aria-label="Families in India, the United States, and the United Kingdom">
            ${Object.entries(regions).map(([code, item]) => `
              <img class="hero-photo hero-photo-${code}" src="${item.image}" alt="" aria-hidden="true">
            `).join("")}
          </div>
        </div>
        <div class="floating-note note-top"><span class="note-icon">✳</span><span>Made for real life<br><strong>and what's next</strong></span></div>
        <div class="floating-note note-bottom"><span class="mini-avatar">C</span><span>One clear step<br><strong>at your pace</strong></span></div>
        <span class="visual-spark spark-one">✳</span><span class="visual-spark spark-two">✦</span>
      </div>
    </section>
    <section class="country-section" id="countries">
      <div class="section-heading">
        <div><p class="eyebrow">Where are you applying?</p><h2>Choose your country.</h2></div>
        <p>We'll tailor the experience to your region<br>and its local currency.</p>
      </div>
      <div class="country-grid">
        ${Object.entries(regions).map(([code, item]) => `
          <a class="country-card ${item.color}" href="/${code}">
            <div class="country-card-copy">
              <div class="country-card-top"><span class="country-code">${code.toUpperCase()}</span><span class="card-arrow" aria-hidden="true">↗</span></div>
              <h3>${item.shortName}</h3>
              <span class="country-currency">${item.currency} · Up to ${item.symbol}10,000</span>
            </div>
            <img class="country-card-image" src="${item.image}" alt="" loading="lazy" decoding="async">
          </a>
        `).join("")}
      </div>
    </section>
    <section class="home-promise">
      <span class="promise-mark">✳</span>
      <p>Good things start with a little clarity.</p>
      <span>Take your time. We're here when you're ready.</span>
    </section>`;
}

function countryView() {
  return `
    <section class="country-hero ${region.color}">
      <div class="country-copy">
        <a href="/" class="back-link"><span aria-hidden="true">←</span> All countries</a>
        <p class="eyebrow"><span class="eyebrow-dot"></span> A fresh start in ${region.shortName}</p>
        <h1>${region.headline}</h1>
        <p class="hero-description">${region.intro}</p>
        <a class="button button-primary" href="/${regionCode}/login">Get started <span aria-hidden="true">↗</span></a>
        <div class="hero-footnote"><span class="check-mark">✓</span> Request up to ${region.symbol}10,000 ${region.currency}</div>
      </div>
      <div class="country-visual">
        <div class="country-image-frame">
          <img src="${region.image}" alt="${region.imageAlt}" decoding="async">
        </div>
        <div class="region-badge"><span>${region.currency}</span><strong>Made for you</strong><small>${region.shortName}</small></div>
        <span class="visual-spark spark-one">✳</span><span class="visual-spark spark-two">✦</span>
      </div>
    </section>
    <section class="benefit-row">
      <article><span class="benefit-number">01</span><div><h2>Start with the basics</h2><p>Share a few details about yourself and your plans.</p></div></article>
      <article><span class="benefit-number">02</span><div><h2>You're in control</h2><p>Choose an amount up to ${region.symbol}10,000 ${region.currency}.</p></div></article>
      <article><span class="benefit-number">03</span><div><h2>A clear confirmation</h2><p>Review your request details as soon as you submit.</p></div></article>
    </section>`;
}

function authView() {
  const next = new URLSearchParams(window.location.search).get("next");
  const safeNext = next && next.startsWith(`/${regionCode}/`) ? next : `/${regionCode}/loan-details`;
  return `
    <section class="form-layout">
      <div class="form-aside ${region.color}">
        <a href="/${regionCode}" class="back-link"><span aria-hidden="true">←</span> Back to ${region.shortName}</a>
        <div class="aside-message">
          <span class="aside-mark">✳</span>
          <p class="eyebrow">Your plans, your pace</p>
          <h1>A good next step begins with you.</h1>
          <p>Sign in or create your account to start a loan request in ${region.shortName}.</p>
        </div>
        <div class="aside-region"><span class="aside-region-code">${region.currency}</span><span>Local requests up to ${region.symbol}10,000</span></div>
      </div>
      <div class="form-panel">
        <div class="form-heading">
          <p class="eyebrow">Welcome</p>
          <h2>Let's get you started.</h2>
          <p>It only takes a moment to pick up where you left off.</p>
        </div>
        <div class="form-tabs" role="tablist" aria-label="Account action">
          <button type="button" class="form-tab active" id="signin-tab" role="tab" aria-selected="true">Sign in</button>
          <button type="button" class="form-tab" id="register-tab" role="tab" aria-selected="false">Create account</button>
        </div>
        <form id="auth-form" class="application-form">
          <input type="hidden" name="next" value="${escapeText(safeNext)}">
          <label for="email">Email address</label>
          <input id="email" name="email" type="email" autocomplete="email" placeholder="you@example.com" required maxlength="254">
          <label for="password">Password</label>
          <input id="password" name="password" type="password" autocomplete="current-password" placeholder="At least 12 characters" required minlength="12" maxlength="128">
          <p class="field-hint" id="password-hint">Use at least 12 characters.</p>
          <div class="form-error" id="auth-error" role="alert" hidden></div>
          <button class="button button-primary button-full" id="auth-submit" type="submit">Sign in <span aria-hidden="true">↗</span></button>
        </form>
        <p class="secure-note"><span aria-hidden="true">⌑</span> Your password is securely hashed, never stored in plain text.</p>
      </div>
    </section>`;
}

function applicationView(email) {
  const safeEmail = escapeText(email);
  return `
    <section class="form-layout application-layout">
      <div class="form-aside ${region.color}">
        <a href="/${regionCode}" class="back-link"><span aria-hidden="true">←</span> Back to ${region.shortName}</a>
        <div class="aside-message">
          <span class="aside-mark">✳</span>
          <p class="eyebrow">Your next chapter</p>
          <h1>Tell us a little about what you're planning.</h1>
          <p>Just the essentials for a first step. You can review your request right after you submit it.</p>
        </div>
        <div class="aside-region"><span class="aside-region-code">${region.currency}</span><span>Up to ${region.symbol}10,000 ${region.currency}</span></div>
      </div>
      <div class="form-panel">
        <div class="form-heading">
          <p class="eyebrow">Loan request · ${region.shortName}</p>
          <h2>Let's start with you.</h2>
          <p>Fields marked <span class="required-star">*</span> are required.</p>
        </div>
        <form id="loan-form" class="application-form">
          <div class="account-chip"><span class="account-chip-icon">✓</span><span>Signed in as <strong>${safeEmail}</strong></span><button type="button" id="signout-button" class="text-button">Sign out</button></div>
          ${regionCode === "in" ? `
          <div class="digilocker-verification">
            <p class="field-hint"><strong id="digilocker-title">Optional e-Aadhaar verification</strong><br><span id="digilocker-description">Verify with DigiLocker before filling in the form. Your form details are not saved while you leave this page.</span></p>
            <label class="consent-label"><input id="digilocker-consent" type="checkbox"><span id="digilocker-consent-label">I consent to DigiLocker sharing my e-Aadhaar with ClearPath for identity verification.</span></label>
            <button class="button button-outline button-small" id="digilocker-start" type="button" disabled><span id="digilocker-button-label">Verify with DigiLocker</span> <span aria-hidden="true">↗</span></button>
            <p class="field-hint" id="digilocker-status" role="status" aria-live="polite"></p>
          </div>` : ""}
          <label for="full-name">Full name <span class="required-star">*</span></label>
          <input id="full-name" name="full_name" type="text" autocomplete="name" placeholder="Your full name" required minlength="2" maxlength="120">
          <label for="phone">Phone number <span class="required-star">*</span></label>
          <div class="phone-input">
            <span class="phone-prefix">${region.phoneCode}</span>
            <input id="phone" name="phone_local" type="tel" autocomplete="tel-national" inputmode="tel" placeholder="${region.phoneExample}" required minlength="6" maxlength="20">
          </div>
          <label for="amount">How much would you like to request? <span class="required-star">*</span></label>
          <div class="amount-input"><span>${region.symbol}</span><input id="amount" name="amount" type="number" min="1" max="10000" step="0.01" placeholder="2,500" required inputmode="decimal"><span class="amount-currency">${region.currency}</span></div>
          <div class="range-hint"><span>Min. ${region.symbol}1</span><span>Up to ${region.symbol}10,000 ${region.currency}</span></div>
          <label for="purpose">What is it for? <span class="required-star">*</span></label>
          <select id="purpose" name="purpose" required>
            <option value="" disabled selected>Select a purpose</option>
            <option value="debt_consolidation">Debt consolidation</option>
            <option value="home_improvement">Home improvement</option>
            <option value="major_purchase">A major purchase</option>
            <option value="medical">Medical expenses</option>
            <option value="other">Something else</option>
          </select>
          <label class="consent-label"><input type="checkbox" name="consent" required><span>I confirm these details are accurate and agree to submit this request.</span></label>
          <div class="form-error" id="loan-error" role="alert" hidden></div>
          <button class="button button-primary button-full" id="loan-submit" type="submit">Send my request <span aria-hidden="true">↗</span></button>
          <p class="form-disclaimer">Submitting a request is not a loan offer or approval.</p>
        </form>
      </div>
    </section>`;
}

function showSuccess(application) {
  const amount = formatAmount(application.amount, application.currency);
  app.innerHTML = `
    <section class="success-layout">
      <div class="success-mark" aria-hidden="true">✓</div>
      <p class="eyebrow"><span class="eyebrow-dot"></span> Request received</p>
      <h1>That's a great first step.</h1>
      <p class="success-copy">Your request has been submitted. Here's a quick summary for your records.</p>
      <div class="success-card">
        <div><span>Requested amount</span><strong>${amount}</strong></div>
        <div><span>Country</span><strong>${region.shortName}</strong></div>
        <div><span>Reference</span><strong class="reference-id">${escapeText(application.id)}</strong></div>
      </div>
      <p class="success-disclaimer">This confirms we received your request. It is not a loan offer or approval.</p>
      <a class="button button-primary" href="/${regionCode}">Back to ${region.shortName} <span aria-hidden="true">↗</span></a>
    </section>`;
  app.focus();
}

function showError(element, error) {
  element.textContent = error.message;
  element.hidden = false;
}

async function setupDigiLocker() {
  const consent = document.querySelector("#digilocker-consent");
  if (!consent) return;

  const verifyButton = document.querySelector("#digilocker-start");
  const status = document.querySelector("#digilocker-status");
  const title = document.querySelector("#digilocker-title");
  const description = document.querySelector("#digilocker-description");
  const consentLabel = document.querySelector("#digilocker-consent-label");
  const buttonLabel = document.querySelector("#digilocker-button-label");
  const query = new URLSearchParams(window.location.search);
  const result = query.get("digilocker");
  if (result) window.history.replaceState(null, "", window.location.pathname);

  let configured = false;
  try {
    const verification = await request("/api/verification/digilocker/status");
    configured = verification.configured;
    if (verification.mode === "mock") {
      title.textContent = "Local DigiLocker demo — not real verification";
      description.textContent =
        "This simulated flow uses synthetic data. It does not verify your identity.";
      consentLabel.textContent =
        "I understand this local demo does not verify my identity.";
      buttonLabel.textContent = "Run local demo";
      if (verification.demo_completed || result === "demo") {
        status.textContent = "Demo completed — no identity was verified.";
      } else {
        status.textContent = "Demo mode is active; this will not verify identity.";
      }
    } else if (verification.verified) {
      status.textContent = "DigiLocker returned a successful e-Aadhaar document.";
    } else if (result === "cancelled") {
      status.textContent = "Verification was cancelled. You can continue without it.";
    } else if (result === "error") {
      status.textContent = "We couldn't complete verification. You can retry or continue without it.";
    } else if (!configured) {
      status.textContent = "DigiLocker sandbox is not configured. You can continue without verification.";
    }
  } catch (error) {
    status.textContent = error.message;
  }

  const updateButton = () => {
    verifyButton.disabled = !configured || !consent.checked;
  };
  consent.addEventListener("change", updateButton);
  verifyButton.addEventListener("click", async () => {
    status.textContent = "";
    verifyButton.disabled = true;
    try {
      const result = await request("/api/verification/digilocker/start", {
        method: "POST",
        body: JSON.stringify({ consent: true }),
      });
      if (!result.authorization_url) throw new Error("DigiLocker did not start verification.");
      window.location.assign(result.authorization_url);
    } catch (error) {
      status.textContent = error.message;
      updateButton();
    }
  });
  updateButton();
}

function setupAuth() {
  const form = document.querySelector("#auth-form");
  const signinTab = document.querySelector("#signin-tab");
  const registerTab = document.querySelector("#register-tab");
  const password = document.querySelector("#password");
  const submit = document.querySelector("#auth-submit");
  const errorBox = document.querySelector("#auth-error");
  let mode = "login";

  function setMode(nextMode) {
    mode = nextMode;
    const registering = mode === "register";
    signinTab.classList.toggle("active", !registering);
    registerTab.classList.toggle("active", registering);
    signinTab.setAttribute("aria-selected", String(!registering));
    registerTab.setAttribute("aria-selected", String(registering));
    password.autocomplete = registering ? "new-password" : "current-password";
    submit.innerHTML = registering
      ? 'Create account <span aria-hidden="true">↗</span>'
      : 'Sign in <span aria-hidden="true">↗</span>';
    errorBox.hidden = true;
  }

  signinTab.addEventListener("click", () => setMode("login"));
  registerTab.addEventListener("click", () => setMode("register"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.hidden = true;
    submit.disabled = true;
    submit.textContent = mode === "register" ? "Creating account…" : "Signing in…";
    const data = new FormData(form);
    try {
      await request(`/api/auth/${mode}`, {
        method: "POST",
        body: JSON.stringify({ email: data.get("email"), password: data.get("password") }),
      });
      window.location.assign(data.get("next"));
    } catch (error) {
      showError(errorBox, error);
      submit.disabled = false;
      setMode(mode);
    }
  });
}

async function setupLoanForm(email) {
  const form = document.querySelector("#loan-form");
  const submit = document.querySelector("#loan-submit");
  const errorBox = document.querySelector("#loan-error");
  setupDigiLocker();
  document.querySelector("#signout-button").addEventListener("click", async () => {
    await request("/api/auth/logout", { method: "POST" });
    window.location.assign(`/${regionCode}/login`);
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.hidden = true;
    submit.disabled = true;
    submit.textContent = "Sending your request…";
    const data = new FormData(form);
    try {
      const application = await request("/api/loans", {
        method: "POST",
        body: JSON.stringify({
          region: regionCode,
          full_name: data.get("full_name"),
          phone: `${region.phoneCode} ${data.get("phone_local").trim()}`,
          amount: Number(data.get("amount")),
          purpose: data.get("purpose"),
        }),
      });
      window.location.assign(`/${regionCode}/loan-success/${application.id}`);
    } catch (error) {
      showError(errorBox, error);
      submit.disabled = false;
      submit.innerHTML = 'Send my request <span aria-hidden="true">↗</span>';
    }
  });
}

async function render() {
  if (page === "home") {
    setAccountLink(false);
    app.innerHTML = homeView();
    return;
  }
  if (!region || !["country", "login", "loan-details", "loan-success"].includes(page)) {
    setAccountLink(false);
    app.innerHTML = `<section class="not-found"><p class="eyebrow">Page not found</p><h1>Let's get you back on track.</h1><a class="button button-primary" href="/">Back home <span aria-hidden="true">↗</span></a></section>`;
    return;
  }
  if (page === "country") {
    setAccountLink(false);
    app.innerHTML = countryView();
    return;
  }
  if (page === "login") {
    setAccountLink(false);
    app.innerHTML = authView();
    setupAuth();
    return;
  }

  if (page === "loan-success") {
    const applicationId = segments[2];
    if (!applicationId) {
      app.innerHTML = `<section class="not-found"><p class="eyebrow">No request selected</p><h1>Choose a loan request to view its confirmation.</h1><a class="button button-primary" href="/${regionCode}/loan-details">Start a request <span aria-hidden="true">↗</span></a></section>`;
      return;
    }

    app.innerHTML = `<div class="loading-state" role="status">Loading your confirmation…</div>`;
    try {
      await request("/api/auth/me");
    } catch (error) {
      if (error.status === 401) {
        const next = encodeURIComponent(window.location.pathname);
        window.location.replace(`/${regionCode}/login?next=${next}`);
        return;
      }
      app.innerHTML = `<section class="not-found"><p class="eyebrow">Confirmation unavailable</p><h1>We couldn't check your sign-in.</h1><p>${escapeText(error.message)}</p><a class="button button-primary" href="/${regionCode}/loan-details">Back to loan details <span aria-hidden="true">↗</span></a></section>`;
      return;
    }

    setAccountLink(true);
    try {
      const application = await request(`/api/loans/${encodeURIComponent(applicationId)}`);
      if (application.region !== regionCode) {
        window.location.replace(`/${application.region}/loan-success/${application.id}`);
        return;
      }
      showSuccess(application);
    } catch (error) {
      const missing = error.status === 404 || error.status === 422;
      const title = missing ? "Request not found" : "Confirmation unavailable";
      const message = missing ? "We couldn't find that loan request." : error.message;
      app.innerHTML = `<section class="not-found"><p class="eyebrow">${title}</p><h1>${escapeText(message)}</h1><a class="button button-primary" href="/${regionCode}/loan-details">Back to loan details <span aria-hidden="true">↗</span></a></section>`;
    }
    return;
  }

  app.innerHTML = `<div class="loading-state" role="status">Checking your sign-in…</div>`;
  try {
    const account = await request("/api/auth/me");
    setAccountLink(true);
    app.innerHTML = applicationView(account.email);
    setupLoanForm(account.email);
  } catch {
    const next = encodeURIComponent(`/${regionCode}/loan-details`);
    window.location.replace(`/${regionCode}/login?next=${next}`);
  }
}

setAccountLink(false);
render();
