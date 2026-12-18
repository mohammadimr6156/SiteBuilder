/* SiteBuilder Client Runtime */
(function () {
  "use strict";

  const CART_KEY = "sb_cart_v1";
  const THEME_KEY = "sb_theme";

  // ---------- Theme ----------
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_KEY, theme);
  }
  const savedTheme = localStorage.getItem(THEME_KEY);
  if (savedTheme === "dark" || savedTheme === "light") {
    document.documentElement.setAttribute("data-theme", savedTheme);
  } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    document.documentElement.setAttribute("data-theme", "dark");
  }
  window.toggleTheme = function () {
    const cur = document.documentElement.getAttribute("data-theme");
    applyTheme(cur === "dark" ? "light" : "dark");
  };

  // ---------- Formatting & Toast ----------
  function formatToman(n, freeLabel = true) {
    const val = Math.max(0, parseInt(n || 0, 10));
    if (val === 0 && freeLabel) return "رایگان";
    return val.toLocaleString("en-US").replace(/,/g, "٬") + " تومان";
  }
  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  window.showToast = function (msg, type = "") {
    let wrap = document.getElementById("toastWrap");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.id = "toastWrap";
      wrap.className = "toast-wrap";
      document.body.appendChild(wrap);
    }
    const el = document.createElement("div");
    el.className = "toast " + type;
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(() => el.remove(), 3200);
  };

  window.copyText = function (text, label) {
    const val = String(text || "");
    if (!val) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(val).then(() => showToast(label || "کپی شد!", "success")).catch(() => fallbackCopy(val, label));
    } else {
      fallbackCopy(val, label);
    }
  };
  function fallbackCopy(val, label) {
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); showToast(label || "کپی شد!", "success"); } catch (_) {}
    ta.remove();
  }

  // ---------- Drawers ----------
  function setBackdrop(open) {
    const bd = document.getElementById("backdrop");
    if (bd) bd.classList.toggle("open", open);
  }
  window.closeAllDrawers = function () {
    document.querySelectorAll(".drawer.open").forEach((d) => d.classList.remove("open"));
    const sb = document.getElementById("adminSidebar");
    if (sb) sb.classList.remove("open");
    setBackdrop(false);
  };
  window.openCartDrawer = function () {
    closeAllDrawers();
    const d = document.getElementById("cartDrawer");
    if (d) {
      d.classList.add("open");
      setBackdrop(true);
      refreshCartDrawer();
    }
  };
  window.openMobileMenu = function () {
    closeAllDrawers();
    const d = document.getElementById("mobileDrawer");
    if (d) { d.classList.add("open"); setBackdrop(true); }
  };
  window.toggleAdminSidebar = function () {
    const sb = document.getElementById("adminSidebar");
    if (!sb) return;
    const isOpen = sb.classList.toggle("open");
    setBackdrop(isOpen);
  };

  // ---------- Cart ----------
  function getCart() {
    try {
      const raw = JSON.parse(localStorage.getItem(CART_KEY) || "[]");
      return Array.isArray(raw) ? raw : [];
    } catch (_) {
      return [];
    }
  }
  function saveCart(items) {
    localStorage.setItem(CART_KEY, JSON.stringify(items));
    updateCartBadges();
  }
  window.clearCart = function () {
    saveCart([]);
  };
  function updateCartBadges() {
    const count = getCart().reduce((acc, i) => acc + (parseInt(i.quantity, 10) || 1), 0);
    document.querySelectorAll("[data-cart-count]").forEach((el) => {
      el.textContent = count;
      el.classList.toggle("hidden", count === 0);
    });
  }
  window.addToCart = function (productId, variantId = null, quantity = 1, openDrawer = true) {
    const items = getCart();
    const pid = parseInt(productId, 10);
    const vid = variantId ? parseInt(variantId, 10) : null;
    const qty = Math.max(1, parseInt(quantity, 10) || 1);
    const existing = items.find((x) => x.product_id === pid && (x.variant_id || null) === vid);
    if (existing) {
      existing.quantity = Math.min(20, (existing.quantity || 1) + qty);
    } else {
      items.push({ product_id: pid, variant_id: vid, quantity: qty });
    }
    saveCart(items);
    showToast("به سبد خرید اضافه شد", "success");
    if (openDrawer) openCartDrawer();
  };
  window.removeFromCart = function (productId, variantId = null) {
    const pid = parseInt(productId, 10);
    const vid = variantId ? parseInt(variantId, 10) : null;
    const next = getCart().filter((x) => !(x.product_id === pid && (x.variant_id || null) === vid));
    saveCart(next);
    refreshCartDrawer();
    if (typeof window.refreshCheckout === "function") window.refreshCheckout();
  };
  window.updateCartQty = function (productId, variantId, delta) {
    const pid = parseInt(productId, 10);
    const vid = variantId ? parseInt(variantId, 10) : null;
    const items = getCart();
    const found = items.find((x) => x.product_id === pid && (x.variant_id || null) === vid);
    if (!found) return;
    found.quantity = (found.quantity || 1) + delta;
    const next = found.quantity <= 0 ? items.filter((x) => x !== found) : items;
    saveCart(next);
    refreshCartDrawer();
    if (typeof window.refreshCheckout === "function") window.refreshCheckout();
  };

  async function fetchCartPreview(couponCode = "") {
    const res = await fetch("/api/cart/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: getCart(), coupon_code: couponCode }),
    });
    return res.json();
  }

  async function refreshCartDrawer() {
    const body = document.getElementById("cartDrawerBody");
    const totalEl = document.getElementById("cartDrawerTotal");
    const foot = document.getElementById("cartDrawerFoot");
    if (!body) return;
    const items = getCart();
    if (!items.length) {
      body.innerHTML = '<div class="center muted" style="padding:48px 10px;"><p class="fw-600">سبد خرید شما خالی است</p><a href="/shop" class="btn btn-soft btn-sm mt-1">مشاهده محصولات</a></div>';
      if (totalEl) totalEl.textContent = "۰ تومان";
      if (foot) foot.classList.add("hidden");
      return;
    }
    body.innerHTML = '<div class="center muted" style="padding:36px;">در حال بارگذاری...</div>';
    try {
      const data = await fetchCartPreview();
      if (!data.items || !data.items.length) {
        saveCart([]);
        return refreshCartDrawer();
      }
      // Sync valid items
      saveCart(data.items.map((i) => ({ product_id: i.product_id, variant_id: i.variant_id, quantity: i.quantity })));
      body.innerHTML = data.items
        .map((i) => `
          <div class="flex gap-2 items-center" style="padding:12px 0; border-bottom:1px solid var(--border);">
            <img src="${escapeHtml(i.cover_image)}" alt="" style="width:62px;height:46px;object-fit:cover;border-radius:10px;flex-shrink:0;">
            <div style="flex:1;min-width:0;">
              <a href="/product/${escapeHtml(i.slug)}" class="fw-700 text-sm" style="display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(i.title)}</a>
              ${i.variant_name ? `<div class="text-xs muted">${escapeHtml(i.variant_name)}</div>` : ""}
              <div class="text-sm fw-700 mt-1" style="color:var(--accent);">${formatToman(i.line_total)}</div>
            </div>
            <div class="flex items-center gap-1">
              ${i.can_qty ? `
                <button class="btn-icon" style="width:28px;height:28px;border-radius:8px;" onclick="updateCartQty(${i.product_id},${i.variant_id || "null"},-1)">−</button>
                <span class="text-sm fw-700" style="min-width:18px;text-align:center;">${i.quantity}</span>
                <button class="btn-icon" style="width:28px;height:28px;border-radius:8px;" onclick="updateCartQty(${i.product_id},${i.variant_id || "null"},1)">+</button>
              ` : ""}
              <button class="btn-icon" style="width:28px;height:28px;border-radius:8px;color:var(--danger);" onclick="removeFromCart(${i.product_id},${i.variant_id || "null"})" title="حذف">×</button>
            </div>
          </div>
        `)
        .join("");
      if (totalEl) totalEl.textContent = formatToman(data.subtotal);
      if (foot) foot.classList.remove("hidden");
    } catch (_) {
      body.innerHTML = '<div class="alert alert-danger">خطا در دریافت اطلاعات سبد خرید.</div>';
    }
  }

  // ---------- Checkout Page ----------
  window.refreshCheckout = async function () {
    const listEl = document.getElementById("checkoutItems");
    if (!listEl) return;
    const couponInput = document.getElementById("couponInput");
    const couponHidden = document.getElementById("couponHidden");
    const cartHidden = document.getElementById("cartHidden");
    const couponMsg = document.getElementById("couponMsg");
    const subEl = document.getElementById("coSubtotal");
    const discRow = document.getElementById("coDiscountRow");
    const discEl = document.getElementById("coDiscount");
    const totalEl = document.getElementById("coTotal");
    const submitBtn = document.getElementById("coSubmitBtn");

    const code = couponInput ? couponInput.value.trim() : "";
    const data = await fetchCartPreview(code);
    if (!data.items || !data.items.length) {
      listEl.innerHTML = '<div class="center muted card card-pad-lg"><p class="fw-700 text-lg">سبد خرید شما خالی است</p><a href="/shop" class="btn btn-primary mt-2">رفتن به فروشگاه</a></div>';
      if (submitBtn) submitBtn.disabled = true;
      if (subEl) subEl.textContent = "۰ تومان";
      if (totalEl) totalEl.textContent = "۰ تومان";
      return;
    }
    const clean = data.items.map((i) => ({ product_id: i.product_id, variant_id: i.variant_id, quantity: i.quantity }));
    saveCart(clean);
    if (cartHidden) cartHidden.value = JSON.stringify(clean);
    if (submitBtn) submitBtn.disabled = false;

    listEl.innerHTML = data.items.map((i) => `
      <div class="flex items-center justify-between gap-2" style="padding:14px 0;border-bottom:1px solid var(--border);">
        <div class="flex items-center gap-2" style="min-width:0;">
          <img src="${escapeHtml(i.cover_image)}" style="width:72px;height:52px;object-fit:cover;border-radius:10px;">
          <div style="min-width:0;">
            <div class="fw-700">${escapeHtml(i.title)}</div>
            <div class="text-xs muted">${escapeHtml(i.product_type_label)}${i.variant_name ? " • " + escapeHtml(i.variant_name) : ""}</div>
            ${i.stock !== null && i.stock < i.quantity ? `<div class="text-xs" style="color:var(--danger);">موجودی فعلی: ${i.stock}</div>` : ""}
          </div>
        </div>
        <div class="flex items-center gap-2">
          ${i.can_qty ? `
            <div class="flex items-center gap-1">
              <button type="button" class="btn-icon" style="width:30px;height:30px;" onclick="updateCartQty(${i.product_id},${i.variant_id || "null"},-1)">−</button>
              <span class="fw-700" style="min-width:20px;text-align:center;">${i.quantity}</span>
              <button type="button" class="btn-icon" style="width:30px;height:30px;" onclick="updateCartQty(${i.product_id},${i.variant_id || "null"},1)">+</button>
            </div>
          ` : ""}
          <div class="fw-800" style="min-width:95px;text-align:left;">${formatToman(i.line_total)}</div>
          <button type="button" class="btn-ghost btn-sm" style="color:var(--danger);" onclick="removeFromCart(${i.product_id},${i.variant_id || "null"})">حذف</button>
        </div>
      </div>
    `).join("");

    if (subEl) subEl.textContent = formatToman(data.subtotal);
    if (data.discount > 0 && data.coupon) {
      if (discRow) discRow.classList.remove("hidden");
      if (discEl) discEl.textContent = "− " + formatToman(data.discount);
      if (couponHidden) couponHidden.value = data.coupon.code;
      if (couponMsg) couponMsg.innerHTML = `<span class="badge badge-success">کد ${escapeHtml(data.coupon.code)} اعمال شد!</span>`;
    } else {
      if (discRow) discRow.classList.add("hidden");
      if (couponHidden) couponHidden.value = "";
      if (couponMsg) couponMsg.innerHTML = data.coupon_error ? `<span class="text-xs" style="color:var(--danger);">${escapeHtml(data.coupon_error)}</span>` : "";
    }
    if (totalEl) totalEl.textContent = formatToman(data.total);
  };

  // ---------- Wishlist ----------
  window.toggleWishlist = async function (productId, btn) {
    try {
      const res = await fetch("/api/wishlist/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ product_id: productId }),
      });
      const data = await res.json();
      if (res.status === 401) {
        showToast("لطفاً ابتدا وارد حساب کاربری شوید", "error");
        setTimeout(() => (window.location.href = "/auth?next=" + encodeURIComponent(window.location.pathname)), 700);
        return;
      }
      if (data.ok && btn) {
        btn.classList.toggle("active", data.saved);
        showToast(data.saved ? "به علاقه‌مندی‌ها اضافه شد" : "از علاقه‌مندی‌ها حذف شد", "success");
      }
    } catch (_) {}
  };

  // ---------- Live Search ----------
  function initSearch() {
    const input = document.getElementById("liveSearchInput");
    const drop = document.getElementById("liveSearchDrop");
    if (!input || !drop) return;
    let timer = null;
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) { drop.classList.add("hidden"); return; }
      timer = setTimeout(async () => {
        try {
          const res = await fetch("/api/search?q=" + encodeURIComponent(q));
          const data = await res.json();
          if (!data.results || !data.results.length) {
            drop.innerHTML = '<div class="muted text-sm center" style="padding:14px;">محصولی یافت نشد</div>';
          } else {
            drop.innerHTML = data.results.map((r) => `
              <a class="search-item" href="/product/${escapeHtml(r.slug)}">
                <img src="${escapeHtml(r.cover_image)}" alt="">
                <div style="flex:1;min-width:0;">
                  <div class="fw-700 text-sm" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(r.title)}</div>
                  <div class="text-xs muted">${escapeHtml(r.type_label)} • ${formatToman(r.price)}</div>
                </div>
              </a>
            `).join("") + `<a class="search-item center fw-600 text-sm" style="justify-content:center;color:var(--accent);" href="/shop?q=${encodeURIComponent(q)}">مشاهده همه نتایج</a>`;
          }
          drop.classList.remove("hidden");
        } catch (_) {}
      }, 220);
    });
    document.addEventListener("click", (e) => {
      if (!input.contains(e.target) && !drop.contains(e.target)) drop.classList.add("hidden");
    });
  }

  // ---------- Order Live Polling & Countdown ----------
  function initOrderTracker() {
    const el = document.getElementById("orderTracker");
    if (!el) return;
    const code = el.dataset.code;
    const initialStatus = el.dataset.status;
    let remaining = parseInt(el.dataset.remaining || "0", 10);
    const timerEl = document.getElementById("orderCountdown");

    if (timerEl && initialStatus === "pending_payment" && remaining > 0) {
      const iv = setInterval(() => {
        remaining = Math.max(0, remaining - 1);
        const m = String(Math.floor(remaining / 60)).padStart(2, "0");
        const s = String(remaining % 60).padStart(2, "0");
        timerEl.textContent = m + ":" + s;
        if (remaining <= 0) {
          clearInterval(iv);
          setTimeout(() => window.location.reload(), 1200);
        }
      }, 1000);
    }

    if (initialStatus === "pending_payment" || initialStatus === "awaiting_verification") {
      setInterval(async () => {
        try {
          const res = await fetch("/api/orders/" + encodeURIComponent(code) + "/status", { cache: "no-store" });
          if (!res.ok) return;
          const data = await res.json();
          if (data.status && data.status !== initialStatus) {
            window.location.reload();
          }
        } catch (_) {}
      }, 3500);
    }
  }

  // ---------- Admin SMS Parser Tester ----------
  window.runSmsTest = async function () {
    const sender = document.getElementById("smsTestSender")?.value || "";
    const body = document.getElementById("smsTestBody")?.value || "";
    const out = document.getElementById("smsTestResult");
    if (!out) return;
    out.innerHTML = '<div class="muted text-sm">در حال تحلیل...</div>';
    try {
      const res = await fetch("/admin/payments/test-sms", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sender, body }),
      });
      const d = await res.json();
      const cls = d.direction === "credit" && d.amount_toman ? "alert-success" : d.direction === "debit" ? "alert-warning" : "alert-danger";
      out.innerHTML = `
        <div class="alert ${cls}" style="flex-direction:column;align-items:flex-start;gap:4px;">
          <div class="fw-700">${escapeHtml(d.reason)}</div>
          <div class="text-sm">نوع: <strong>${escapeHtml(d.direction)}</strong> | بانک: <strong>${escapeHtml(d.bank || "نامشخص")}</strong> | واحد: <strong>${escapeHtml(d.currency)}</strong></div>
          <div class="text-sm">مبلغ استخراج‌شده (تومان): <strong>${d.amount_toman ? formatToman(d.amount_toman) : "—"}</strong></div>
        </div>
      `;
    } catch (_) {
      out.innerHTML = '<div class="alert alert-danger">خطا در ارتباط با سرور</div>';
    }
  };

  // ---------- Unified Auth Step ----------
  window.checkAuthIdentifier = async function () {
    const inp = document.getElementById("authIdentifier");
    const errEl = document.getElementById("authStepErr");
    if (!inp) return;
    const val = inp.value.trim();
    if (!val) {
      if (errEl) { errEl.textContent = "لطفاً شماره موبایل یا ایمیل را وارد کنید."; errEl.classList.remove("hidden"); }
      return;
    }
    try {
      const res = await fetch("/api/auth/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier: val }),
      });
      const data = await res.json();
      if (!data.ok) {
        if (errEl) { errEl.textContent = data.error || "ورودی نامعتبر است."; errEl.classList.remove("hidden"); }
        return;
      }
      if (errEl) errEl.classList.add("hidden");
      document.getElementById("authStep1").classList.add("hidden");
      if (data.exists) {
        document.getElementById("loginIdHidden").value = data.normalized;
        document.getElementById("loginIdDisplay").textContent = data.normalized;
        document.getElementById("authLoginForm").classList.remove("hidden");
        document.getElementById("loginPassInput").focus();
      } else {
        document.getElementById("regIdHidden").value = data.normalized;
        document.getElementById("regIdDisplay").textContent = data.normalized;
        document.getElementById("authRegisterForm").classList.remove("hidden");
        document.getElementById("regNameInput").focus();
      }
    } catch (_) {
      showToast("خطا در بررسی اطلاعات", "error");
    }
  };
  window.resetAuthStep = function () {
    document.getElementById("authStep1").classList.remove("hidden");
    document.getElementById("authLoginForm").classList.add("hidden");
    document.getElementById("authRegisterForm").classList.add("hidden");
    document.getElementById("authIdentifier").focus();
  };

  // ---------- Init ----------
  document.addEventListener("DOMContentLoaded", () => {
    updateCartBadges();
    initSearch();
    initOrderTracker();
    if (document.getElementById("checkoutItems")) window.refreshCheckout();
    if (document.body.dataset.clearCart === "1") {
      window.clearCart();
    }
  });
})();
