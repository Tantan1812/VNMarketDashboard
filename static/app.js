const state = {
  user: null,
  authMode: "login",
  market: null,
  portfolio: [],
  alerts: [],
  watchlist: ["VCB", "FPT", "HPG", "TCB", "MWG", "SSI", "VNM", "PNJ"],
  chartMode: "gold",
  goldUnit: "luong",
  refreshTimer: null,
};

const fmtVnd = (n) => new Intl.NumberFormat("vi-VN").format(Math.round(n || 0)) + " đ";
const fmtNum = (n, d = 0) =>
  new Intl.NumberFormat("vi-VN", { minimumFractionDigits: d, maximumFractionDigits: d }).format(n || 0);
const fmtMil = (n) => (n / 1_000_000).toFixed(2) + " tr";
const escapeHtml = (str) =>
  String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

function stockColorClass(stock) {
  if (stock.price >= stock.ceiling) return "ceil";
  if (stock.price <= stock.floor) return "floor";
  if (stock.change > 0) return "up";
  if (stock.change < 0) return "down";
  return "ref";
}

function signPrefix(n) {
  return n > 0 ? "+" : "";
}

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiPost(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function apiDelete(url) {
  const res = await fetch(url, { method: "DELETE" });
  return res.json();
}

function getCurrentPrice(assetType, symbol) {
  if (!state.market) return 0;
  if (assetType === "gold") {
    const g = state.market.gold.find((x) => x.id === symbol);
    return g ? g.sell : 0;
  }
  const s = state.market.stocks.find((x) => x.symbol === symbol);
  return s ? s.price : 0;
}

function renderIndices() {
  const el = document.getElementById("indicesStrip");
  if (!state.market) return;
  el.innerHTML = state.market.indices
    .map((idx) => {
      const cls = idx.change > 0 ? "up" : idx.change < 0 ? "down" : "ref";
      return `
        <div class="index-chip">
          <div>
            <strong>${idx.name}</strong>
            <span class="muted-text">${fmtNum(idx.valueBil, 0)} tỷ đ</span>
          </div>
          <div style="text-align:right">
            <strong class="${cls}">${fmtNum(idx.value, 2)}</strong>
            <span class="${cls}" style="font-size:0.82rem">${signPrefix(idx.change)}${fmtNum(idx.change, 2)} (${signPrefix(idx.changePct)}${fmtNum(idx.changePct, 2)}%)</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderKpis() {
  if (!state.market) return;
  let totalValue = 0;
  let totalCost = 0;
  let goldValue = 0;
  let stockValue = 0;

  for (const item of state.portfolio) {
    const curPrice = getCurrentPrice(item.assetType, item.symbol);
    const val = curPrice * item.quantity;
    const cost = item.avgPrice * item.quantity;
    totalValue += val;
    totalCost += cost;
    if (item.assetType === "gold") goldValue += val;
    else stockValue += val;
  }

  const pnl = totalValue - totalCost;
  const pnlPct = totalCost > 0 ? (pnl / totalCost) * 100 : 0;
  const pnlCls = pnl >= 0 ? "up" : "down";

  document.getElementById("kpiTotalAsset").textContent = fmtVnd(totalValue);
  document.getElementById("kpiTotalPnl").innerHTML = `<span class="${pnlCls}">${signPrefix(pnl)}${fmtVnd(pnl)} (${signPrefix(pnlPct)}${fmtNum(pnlPct, 2)}%)</span>`;

  const sjc = state.market.gold[0];
  const nhan = state.market.gold.find((g) => g.id === "nhan_9999") || state.market.gold[state.market.gold.length - 1];
  const wg = state.market.worldGold;

  if (sjc) {
    document.getElementById("kpiSjcSell").textContent = fmtVnd(sjc.sell);
    document.getElementById("kpiSjcSpread").textContent = `Mua vào: ${fmtVnd(sjc.buy)} | Chênh: ${fmtMil(sjc.spread)}`;
  }
  if (nhan) {
    document.getElementById("kpiNhanSell").textContent = fmtVnd(nhan.sell);
    document.getElementById("kpiWorldGold").textContent = `Thế giới: $${fmtNum(wg.xauUsd, 1)}/oz (~${fmtMil(wg.convertedVnd)})`;
  }

  const goldPct = totalValue > 0 ? (goldValue / totalValue) * 100 : 0;
  const stockPct = totalValue > 0 ? (stockValue / totalValue) * 100 : 0;
  document.getElementById("kpiAllocation").textContent = `${fmtNum(goldPct, 0)}% Vàng / ${fmtNum(stockPct, 0)}% CP`;
  document.getElementById("kpiHoldingCount").textContent = `${state.portfolio.length} khoản đầu tư đang nắm giữ`;

  return { goldValue, stockValue, totalValue };
}

function renderAlertsBanner() {
  const banner = document.getElementById("alertBanner");
  document.getElementById("alertCountBadge").textContent = String(state.alerts.length);
  if (!state.market || !state.alerts.length) {
    banner.classList.add("hidden");
    return;
  }

  const triggered = state.alerts.filter((al) => {
    if (!al.enabled) return false;
    const cur = getCurrentPrice(al.assetType, al.symbol);
    if (!cur) return false;
    return al.condition === "above" ? cur >= al.targetPrice : cur <= al.targetPrice;
  });

  if (!triggered.length) {
    banner.classList.add("hidden");
    return;
  }

  banner.classList.remove("hidden");
  banner.innerHTML =
    `<strong>⚠ Cảnh báo giá kích hoạt (${triggered.length}):</strong> ` +
    triggered
      .map((al) => {
        const cur = getCurrentPrice(al.assetType, al.symbol);
        const op = al.condition === "above" ? "≥" : "≤";
        return `<span>[${escapeHtml(al.label || al.symbol)}: <b>${fmtVnd(cur)}</b> ${op} ${fmtVnd(al.targetPrice)}]</span>`;
      })
      .join(" ");
}

function renderTrendChart() {
  const wrap = document.getElementById("trendChartWrap");
  if (!state.market) return;
  const hist = state.market.history;
  const dates = hist.dates;

  const width = 760;
  const height = 270;
  const padL = 62;
  const padR = 20;
  const padT = 22;
  const padB = 32;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  let seriesA = [];
  let seriesB = [];
  let labelA = "";
  let labelB = "";
  let formatVal = (v) => fmtNum(v, 2);

  if (state.chartMode === "gold") {
    seriesA = hist.sjc;
    seriesB = hist.nhan9999;
    labelA = "SJC";
    labelB = "Nhẫn 9999";
    formatVal = (v) => fmtMil(v);
  } else {
    seriesA = hist.vnindex;
    labelA = "VN-Index";
    formatVal = (v) => fmtNum(v, 2);
  }

  const allVals = [...seriesA, ...seriesB];
  const minVal = Math.min(...allVals) * 0.996;
  const maxVal = Math.max(...allVals) * 1.004;
  const range = maxVal - minVal || 1;

  const xPos = (i) => padL + (i / (dates.length - 1)) * plotW;
  const yPos = (v) => padT + plotH - ((v - minVal) / range) * plotH;

  const pathFor = (arr) => arr.map((v, i) => `${i === 0 ? "M" : "L"}${xPos(i).toFixed(1)},${yPos(v).toFixed(1)}`).join(" ");

  const gridLines = [0, 0.25, 0.5, 0.75, 1]
    .map((t) => {
      const y = padT + plotH * t;
      const val = maxVal - range * t;
      return `
        <line x1="${padL}" y1="${y}" x2="${width - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="3,3" />
        <text x="${padL - 8}" y="${y + 4}" text-anchor="end" fill="var(--muted)" font-size="11">${formatVal(val)}</text>
      `;
    })
    .join("");

  const xLabels = [0, 7, 14, 21, 29]
    .map((i) => `<text x="${xPos(i)}" y="${height - 8}" text-anchor="middle" fill="var(--muted)" font-size="11">${dates[i]}</text>`)
    .join("");

  const lineA = `<path d="${pathFor(seriesA)}" fill="none" stroke="${state.chartMode === "gold" ? "#f5b731" : "#3b82f6"}" stroke-width="2.5" />`;
  const lineB = seriesB.length
    ? `<path d="${pathFor(seriesB)}" fill="none" stroke="#10b981" stroke-width="2.2" stroke-dasharray="5,3" />`
    : "";

  const legend = seriesB.length
    ? `<g transform="translate(${padL}, 12)">
         <circle cx="0" cy="0" r="4" fill="#f5b731"/><text x="8" y="4" fill="var(--text)" font-size="11">${labelA}</text>
         <circle cx="65" cy="0" r="4" fill="#10b981"/><text x="73" y="4" fill="var(--text)" font-size="11">${labelB}</text>
       </g>`
    : `<g transform="translate(${padL}, 12)">
         <circle cx="0" cy="0" r="4" fill="#3b82f6"/><text x="8" y="4" fill="var(--text)" font-size="11">${labelA}</text>
       </g>`;

  wrap.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" style="width:100%;height:auto;display:block">
      ${gridLines}
      ${xLabels}
      ${lineA}
      ${lineB}
      ${legend}
      <line id="hoverGuide" x1="0" y1="${padT}" x2="0" y2="${padT + plotH}" stroke="var(--muted)" stroke-dasharray="2,2" opacity="0" />
    </svg>
    <div id="chartTooltip" class="chart-tooltip hidden"></div>
  `;

  const svg = wrap.querySelector("svg");
  const guide = wrap.querySelector("#hoverGuide");
  const tooltip = wrap.querySelector("#chartTooltip");

  svg.addEventListener("mousemove", (e) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * width;
    const idx = Math.max(0, Math.min(dates.length - 1, Math.round(((relX - padL) / plotW) * (dates.length - 1))));
    const gx = xPos(idx);
    guide.setAttribute("x1", gx);
    guide.setAttribute("x2", gx);
    guide.setAttribute("opacity", "1");

    let html = `<div><strong>Ngày ${dates[idx]}</strong></div><div>${labelA}: <b>${formatVal(seriesA[idx])}</b></div>`;
    if (seriesB.length) html += `<div>${labelB}: <b>${formatVal(seriesB[idx])}</b></div>`;
    tooltip.innerHTML = html;
    tooltip.classList.remove("hidden");
    tooltip.style.left = `${Math.min(e.clientX - rect.left + 12, rect.width - 150)}px`;
    tooltip.style.top = `${Math.max(10, e.clientY - rect.top - 40)}px`;
  });

  svg.addEventListener("mouseleave", () => {
    guide.setAttribute("opacity", "0");
    tooltip.classList.add("hidden");
  });
}

function renderAllocationAndWorld(totals) {
  const donut = document.getElementById("allocationDonutWrap");
  const wgBox = document.getElementById("worldGoldBox");
  if (!state.market || !totals) return;

  const { goldValue, stockValue, totalValue } = totals;
  const goldPct = totalValue > 0 ? (goldValue / totalValue) * 100 : 50;
  const stockPct = totalValue > 0 ? (stockValue / totalValue) * 100 : 50;
  const r = 46;
  const c = 2 * Math.PI * r;
  const goldLen = (goldPct / 100) * c;

  donut.innerHTML = `
    <svg width="120" height="120" viewBox="0 0 120 120">
      <circle cx="60" cy="60" r="${r}" fill="none" stroke="#3b82f6" stroke-width="16" />
      <circle cx="60" cy="60" r="${r}" fill="none" stroke="#f5b731" stroke-width="16"
        stroke-dasharray="${goldLen} ${c}" transform="rotate(-90 60 60)" />
      <text x="60" y="64" text-anchor="middle" fill="var(--text)" font-size="13" font-weight="700">${fmtNum(goldPct, 0)}% / ${fmtNum(stockPct, 0)}%</text>
    </svg>
    <div style="font-size:0.85rem">
      <div><span class="gold-text">● Vàng:</span> <strong>${fmtVnd(goldValue)}</strong></div>
      <div style="margin-top:6px"><span style="color:var(--accent)">● Cổ phiếu:</span> <strong>${fmtVnd(stockValue)}</strong></div>
    </div>
  `;

  const wg = state.market.worldGold;
  wgBox.innerHTML = `
    <div class="info-row"><span>Vàng thế giới (XAU/USD)</span><strong>$${fmtNum(wg.xauUsd, 2)} / oz</strong></div>
    <div class="info-row"><span>Tỷ giá USD/VND</span><strong>${fmtVnd(wg.usdVnd)}</strong></div>
    <div class="info-row"><span>Quy đổi thế giới</span><strong>${fmtVnd(wg.convertedVnd)} / lượng</strong></div>
    <div class="info-row"><span>Chênh lệch SJC vs Thế giới</span><strong class="gold-text">+${fmtVnd(wg.sjcPremium)}</strong></div>
  `;
}

function renderGoldTables() {
  if (!state.market) return;
  const div = state.goldUnit === "chi" ? 10 : 1;
  const unitText = state.goldUnit === "chi" ? "chỉ" : "lượng";
  const catFilter = document.getElementById("goldCategoryFilter")?.value || "ALL";

  const sjcMieng = state.market.gold.find((g) => g.category === "Vàng miếng") || state.market.gold[0];
  const nhanTron = state.market.gold.find((g) => g.category === "Vàng nhẫn trơn 9999") || state.market.gold[state.market.gold.length - 1];
  const diffMiengNhan = sjcMieng && nhanTron ? sjcMieng.sell - nhanTron.sell : 0;

  const summaryEl = document.getElementById("goldSummaryStrip");
  if (summaryEl && sjcMieng && nhanTron) {
    summaryEl.innerHTML = `
      <article class="kpi-card">
        <div class="kpi-label">Vàng miếng (${sjcMieng.brand})</div>
        <div class="kpi-value gold-text">${fmtVnd(sjcMieng.sell / div)} <small class="muted-text">/ ${unitText}</small></div>
        <div class="kpi-sub">Mua vào: ${fmtVnd(sjcMieng.buy / div)} | Chênh: ${fmtVnd(sjcMieng.spread / div)}</div>
      </article>
      <article class="kpi-card">
        <div class="kpi-label">Vàng nhẫn trơn 9999 (${nhanTron.brand})</div>
        <div class="kpi-value up">${fmtVnd(nhanTron.sell / div)} <small class="muted-text">/ ${unitText}</small></div>
        <div class="kpi-sub">Mua vào: ${fmtVnd(nhanTron.buy / div)} | Chênh: ${fmtVnd(nhanTron.spread / div)}</div>
      </article>
      <article class="kpi-card">
        <div class="kpi-label">Chênh lệch Miếng vs Nhẫn trơn</div>
        <div class="kpi-value">${signPrefix(diffMiengNhan)}${fmtVnd(diffMiengNhan / div)}</div>
        <div class="kpi-sub">Vàng miếng đang ${diffMiengNhan >= 0 ? "cao hơn" : "thấp hơn"} nhẫn trơn 9999</div>
      </article>
    `;
  }

  const filteredGold = state.market.gold.filter((g) => catFilter === "ALL" || g.category === catFilter);
  const catBadgeClass = (cat) => {
    if (cat === "Vàng nhẫn trơn 9999") return "cat-nhan";
    if (cat === "Vàng trang sức") return "cat-trang-suc";
    return "cat-mieng";
  };

  const rowsHtml = filteredGold
    .map((g) => {
      const chgCls = g.change > 0 ? "up" : g.change < 0 ? "down" : "ref";
      const cat = g.category || "Vàng miếng";
      return `
        <tr>
          <td>
            <strong>${g.brand}</strong><br>
            <span class="muted-text">${g.type}</span><br>
            <span class="cat-badge ${catBadgeClass(cat)}">${cat}</span>
          </td>
          <td class="num">${fmtVnd(g.buy / div)}</td>
          <td class="num gold-text"><strong>${fmtVnd(g.sell / div)}</strong></td>
          <td class="num">${fmtVnd(g.spread / div)}</td>
          <td class="num ${chgCls}">${signPrefix(g.change)}${fmtVnd(g.change / div)}</td>
        </tr>
      `;
    })
    .join("");

  document.getElementById("fullGoldTable").innerHTML = `
    <table>
      <thead>
        <tr><th>Thương hiệu &amp; Phân loại</th><th class="num">Mua vào (${unitText})</th><th class="num">Bán ra (${unitText})</th><th class="num">Chênh lệch</th><th class="num">Biến động</th></tr>
      </thead>
      <tbody>${rowsHtml}</tbody>
    </table>
  `;

  const quickItems = [
    ...state.market.gold.filter((g) => g.category === "Vàng miếng").slice(0, 2),
    ...state.market.gold.filter((g) => g.category === "Vàng nhẫn trơn 9999").slice(0, 2),
  ];
  document.getElementById("quickGoldTable").innerHTML = `
    <table>
      <thead><tr><th>Loại vàng</th><th class="num">Mua vào</th><th class="num">Bán ra</th></tr></thead>
      <tbody>
        ${quickItems
          .map(
            (g) =>
              `<tr><td><strong>${g.brand}</strong><br><span class="cat-badge ${catBadgeClass(g.category)}">${g.category || "Vàng miếng"}</span></td><td class="num">${fmtVnd(g.buy)}</td><td class="num gold-text"><strong>${fmtVnd(g.sell)}</strong></td></tr>`
          )
          .join("")}
      </tbody>
    </table>
  `;
}

function renderStockTables() {
  if (!state.market) return;
  const search = document.getElementById("stockSearch").value.trim().toUpperCase();
  const ex = document.getElementById("exchangeFilter").value;
  const sector = document.getElementById("sectorFilter").value;

  const filtered = state.market.stocks.filter((s) => {
    if (search && !s.symbol.includes(search) && !s.name.toUpperCase().includes(search)) return false;
    if (ex === "WATCHLIST" && !state.watchlist.includes(s.symbol)) return false;
    if (ex !== "ALL" && ex !== "WATCHLIST" && s.exchange !== ex) return false;
    if (sector !== "ALL" && s.sector !== sector) return false;
    return true;
  });

  const makeRow = (s) => {
    const cls = stockColorClass(s);
    const starred = state.watchlist.includes(s.symbol);
    return `
      <tr>
        <td><button class="star-btn ${starred ? "active" : ""}" data-star="${s.symbol}" title="Theo dõi">${starred ? "★" : "☆"}</button></td>
        <td><strong>${s.symbol}</strong> <span class="muted-text">${s.exchange}</span><br><span class="muted-text">${s.name}</span></td>
        <td>${s.sector}</td>
        <td class="num ceil">${fmtNum(s.ceiling)}</td>
        <td class="num ref">${fmtNum(s.ref)}</td>
        <td class="num floor">${fmtNum(s.floor)}</td>
        <td class="num ${cls}"><strong>${fmtNum(s.price)}</strong></td>
        <td class="num ${cls}">${signPrefix(s.change)}${fmtNum(s.change)} (${signPrefix(s.changePct)}${fmtNum(s.changePct, 2)}%)</td>
        <td class="num">${fmtNum(s.volume)}</td>
      </tr>
    `;
  };

  document.getElementById("fullStockTable").innerHTML = `
    <table>
      <thead>
        <tr>
          <th></th><th>Mã / Tên</th><th>Ngành</th><th class="num">Trần</th><th class="num">TC</th><th class="num">Sàn</th>
          <th class="num">Khớp lệnh</th><th class="num">Thay đổi</th><th class="num">KLGD</th>
        </tr>
      </thead>
      <tbody>${filtered.map(makeRow).join("") || `<tr><td colspan="9" class="muted-text">Không tìm thấy mã phù hợp</td></tr>`}</tbody>
    </table>
  `;

  const wlStocks = state.market.stocks.filter((s) => state.watchlist.includes(s.symbol)).slice(0, 6);
  document.getElementById("quickWatchlistTable").innerHTML = `
    <table>
      <thead><tr><th>Mã</th><th class="num">Giá</th><th class="num">Thay đổi</th></tr></thead>
      <tbody>
        ${wlStocks
          .map((s) => {
            const cls = stockColorClass(s);
            return `<tr><td><strong>${s.symbol}</strong> <span class="muted-text">${s.name}</span></td><td class="num ${cls}"><strong>${fmtNum(s.price)}</strong></td><td class="num ${cls}">${signPrefix(s.changePct)}${fmtNum(s.changePct, 2)}%</td></tr>`;
          })
          .join("")}
      </tbody>
    </table>
  `;
}

function renderPortfolioTable() {
  const el = document.getElementById("portfolioTable");
  if (!state.market) return;

  if (!state.user) {
    el.innerHTML = `
      <div class="auth-gate-box">
        <p><strong>Đăng nhập để quản lý danh mục riêng của bạn</strong></p>
        <p class="muted-text">Mỗi tài khoản có danh mục vàng &amp; cổ phiếu riêng biệt, tự động tính lãi/lỗ theo thời gian thực.</p>
        <button class="btn btn-primary" type="button" onclick="openAuthModal('login')">Đăng nhập / Đăng ký</button>
      </div>
    `;
    return;
  }

  if (!state.portfolio.length) {
    el.innerHTML = `<p class="muted-text">Chưa có tài sản nào. Hãy thêm vàng hoặc cổ phiếu ở form bên trái.</p>`;
    return;
  }

  const rows = state.portfolio
    .map((item) => {
      const curPrice = getCurrentPrice(item.assetType, item.symbol);
      const marketVal = curPrice * item.quantity;
      const costVal = item.avgPrice * item.quantity;
      const pnl = marketVal - costVal;
      const pnlPct = costVal > 0 ? (pnl / costVal) * 100 : 0;
      const cls = pnl >= 0 ? "up" : "down";
      const typeLabel = item.assetType === "gold" ? "Vàng" : "Cổ phiếu";

      return `
        <tr>
          <td><strong>${escapeHtml(item.name || item.symbol)}</strong><br><span class="muted-text">${typeLabel} • ${escapeHtml(item.note || "-")}</span></td>
          <td class="num">${fmtNum(item.quantity, item.assetType === "gold" ? 2 : 0)} ${escapeHtml(item.unit)}</td>
          <td class="num">${fmtVnd(item.avgPrice)}</td>
          <td class="num"><strong>${fmtVnd(curPrice)}</strong></td>
          <td class="num"><strong>${fmtVnd(marketVal)}</strong></td>
          <td class="num ${cls}">${signPrefix(pnl)}${fmtVnd(pnl)}<br><small>(${signPrefix(pnlPct)}${fmtNum(pnlPct, 2)}%)</small></td>
          <td class="num"><button class="btn btn-danger" data-del-pf="${escapeHtml(item.id)}">Xóa</button></td>
        </tr>
      `;
    })
    .join("");

  el.innerHTML = `
    <table>
      <thead>
        <tr><th>Tài sản</th><th class="num">SL</th><th class="num">Giá vốn</th><th class="num">Giá TT</th><th class="num">Giá trị</th><th class="num">Lãi / Lỗ</th><th></th></tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderAlertsTable() {
  const el = document.getElementById("alertsTable");
  if (!state.user) {
    el.innerHTML = `
      <div class="auth-gate-box">
        <p><strong>Đăng nhập để đặt cảnh báo giá cá nhân</strong></p>
        <p class="muted-text">Nhận thông báo ngay trên dashboard khi giá vàng hoặc cổ phiếu chạm ngưỡng mục tiêu.</p>
        <button class="btn btn-primary" type="button" onclick="openAuthModal('login')">Đăng nhập / Đăng ký</button>
      </div>
    `;
    return;
  }
  if (!state.alerts.length) {
    el.innerHTML = `<p class="muted-text">Chưa có cảnh báo giá nào.</p>`;
    return;
  }

  const rows = state.alerts
    .map((al) => {
      const cur = getCurrentPrice(al.assetType, al.symbol);
      const hit = al.condition === "above" ? cur >= al.targetPrice : cur <= al.targetPrice;
      const statusHtml = hit
        ? `<span class="down"><strong>● ĐÃ CHẠM NGƯỠNG</strong></span>`
        : `<span class="up">Đang theo dõi</span>`;
      const condText = al.condition === "above" ? "≥" : "≤";
      return `
        <tr>
          <td><strong>${escapeHtml(al.label || al.symbol)}</strong></td>
          <td class="num">${fmtVnd(cur)}</td>
          <td class="num">${condText} <strong>${fmtVnd(al.targetPrice)}</strong></td>
          <td>${statusHtml}</td>
          <td class="num"><button class="btn btn-danger" data-del-al="${escapeHtml(al.id)}">Xóa</button></td>
        </tr>
      `;
    })
    .join("");

  el.innerHTML = `
    <table>
      <thead><tr><th>Tài sản</th><th class="num">Giá hiện tại</th><th class="num">Ngưỡng cảnh báo</th><th>Trạng thái</th><th></th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function populateSelectOptions() {
  if (!state.market) return;
  const sectorSel = document.getElementById("sectorFilter");
  if (sectorSel.options.length <= 1) {
    const sectors = [...new Set(state.market.stocks.map((s) => s.sector))];
    sectors.forEach((sec) => {
      const opt = document.createElement("option");
      opt.value = sec;
      opt.textContent = sec;
      sectorSel.appendChild(opt);
    });
  }

  const syncFormSymbols = (typeSelectId, symSelectId, unitLabelId) => {
    const type = document.getElementById(typeSelectId).value;
    const symSel = document.getElementById(symSelectId);
    if (unitLabelId) document.getElementById(unitLabelId).textContent = type === "gold" ? "lượng" : "cp";
    const current = symSel.value;
    if (type === "gold") {
      symSel.innerHTML = state.market.gold.map((g) => `<option value="${g.id}">${g.brand} (${fmtVnd(g.sell)})</option>`).join("");
    } else {
      symSel.innerHTML = state.market.stocks.map((s) => `<option value="${s.symbol}">${s.symbol} — ${s.name} (${fmtNum(s.price)} đ)</option>`).join("");
    }
    if ([...symSel.options].some((o) => o.value === current)) symSel.value = current;
  };

  syncFormSymbols("pfAssetType", "pfSymbol", "pfUnitLabel");
  syncFormSymbols("alAssetType", "alSymbol", null);
}

function renderAuthArea() {
  const area = document.getElementById("authArea");
  if (state.user) {
    area.innerHTML = `
      <span class="user-pill">👤 ${escapeHtml(state.user)}</span>
      <button id="logoutBtn" class="btn btn-secondary" type="button">Đăng xuất</button>
    `;
    document.getElementById("logoutBtn").addEventListener("click", async () => {
      await apiPost("/api/auth/logout", {});
      state.user = null;
      state.portfolio = [];
      state.alerts = [];
      state.watchlist = ["VCB", "FPT", "HPG", "TCB", "MWG", "SSI", "VNM", "PNJ"];
      renderAll();
    });
  } else {
    area.innerHTML = `<button id="openLoginBtn" class="btn btn-primary" type="button">Đăng nhập</button>`;
    document.getElementById("openLoginBtn").addEventListener("click", () => openAuthModal("login"));
  }
}

function openAuthModal(mode = "login") {
  state.authMode = mode;
  document.querySelectorAll("[data-auth-mode]").forEach((b) => {
    b.classList.toggle("active", b.dataset.authMode === mode);
  });
  document.getElementById("authSubmitBtn").textContent = mode === "login" ? "Đăng nhập" : "Tạo tài khoản";
  document.getElementById("authError").classList.add("hidden");
  document.getElementById("authModal").classList.remove("hidden");
  setTimeout(() => document.getElementById("authUsername").focus(), 30);
}

function closeAuthModal() {
  document.getElementById("authModal").classList.add("hidden");
}

function renderAll() {
  if (!state.market) return;
  renderAuthArea();
  const badge = document.getElementById("sourceBadge");
  if (state.market.source === "live") {
    badge.className = "badge badge-live";
    badge.textContent = `● Trực tiếp (${(state.market.liveSources || []).join(", ")})`;
  } else {
    badge.className = "badge badge-demo";
    badge.textContent = "● Mô phỏng (Offline Demo)";
  }
  const sjcTimeNote = state.market.sjcUpdatedAt ? ` (SJC niêm yết: ${state.market.sjcUpdatedAt})` : "";
  document.getElementById("updatedAt").textContent = `Cập nhật: ${state.market.updatedAt}${sjcTimeNote}`;

  populateSelectOptions();
  renderIndices();
  const totals = renderKpis();
  renderAlertsBanner();
  renderTrendChart();
  renderAllocationAndWorld(totals);
  renderGoldTables();
  renderStockTables();
  renderPortfolioTable();
  renderAlertsTable();
}

async function loadData(force = false) {
  const [market, auth] = await Promise.all([
    apiGet(`/api/market${force ? "?refresh=1" : ""}`),
    apiGet("/api/auth/me"),
  ]);
  state.market = market;
  state.user = auth.authenticated ? auth.username : null;

  if (state.user) {
    const [portfolio, alerts, watchlist] = await Promise.all([
      apiGet("/api/portfolio"),
      apiGet("/api/alerts"),
      apiGet("/api/watchlist"),
    ]);
    state.portfolio = portfolio;
    state.alerts = alerts;
    state.watchlist = watchlist;
  } else {
    state.portfolio = [];
    state.alerts = [];
  }
  renderAll();
}

function setupEvents() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelector(`.tab-btn[data-tab="${btn.dataset.jump}"]`).click();
    });
  });

  document.querySelectorAll(".seg-btn[data-chart]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".seg-btn[data-chart]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.chartMode = btn.dataset.chart;
      renderTrendChart();
    });
  });

  document.querySelectorAll("[data-gold-unit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-gold-unit]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.goldUnit = btn.dataset.goldUnit;
      renderGoldTables();
    });
  });

  document.getElementById("goldCategoryFilter").addEventListener("change", renderGoldTables);

  ["stockSearch", "exchangeFilter", "sectorFilter"].forEach((id) => {
    document.getElementById(id).addEventListener("input", renderStockTables);
  });

  document.getElementById("pfAssetType").addEventListener("change", populateSelectOptions);
  document.getElementById("alAssetType").addEventListener("change", populateSelectOptions);

  document.querySelectorAll("[data-auth-mode]").forEach((btn) => {
    btn.addEventListener("click", () => openAuthModal(btn.dataset.authMode));
  });
  document.getElementById("closeAuthModal").addEventListener("click", closeAuthModal);
  document.getElementById("authModal").addEventListener("click", (e) => {
    if (e.target.id === "authModal") closeAuthModal();
  });

  document.getElementById("authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("authError");
    errEl.classList.add("hidden");
    const username = document.getElementById("authUsername").value.trim();
    const password = document.getElementById("authPassword").value;
    if (!username) {
      errEl.textContent = "Vui lòng nhập tên đăng nhập (tối thiểu 3 ký tự).";
      errEl.classList.remove("hidden");
      document.getElementById("authUsername").focus();
      return;
    }
    if (password.length < 4) {
      errEl.textContent = "Vui lòng nhập mật khẩu (ít nhất 4 ký tự).";
      errEl.classList.remove("hidden");
      document.getElementById("authPassword").focus();
      return;
    }
    const url = state.authMode === "login" ? "/api/auth/login" : "/api/auth/register";
    try {
      await apiPost(url, { username, password });
      e.target.reset();
      closeAuthModal();
      await loadData(false);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  document.getElementById("portfolioForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.user) {
      openAuthModal("login");
      return;
    }
    const assetType = document.getElementById("pfAssetType").value;
    const symbol = document.getElementById("pfSymbol").value;
    const quantity = Number(document.getElementById("pfQty").value);
    const avgPrice = Number(document.getElementById("pfAvgPrice").value);
    const note = document.getElementById("pfNote").value.trim();

    let name = symbol;
    if (assetType === "gold") {
      const g = state.market.gold.find((x) => x.id === symbol);
      if (g) name = g.brand;
    } else {
      const s = state.market.stocks.find((x) => x.symbol === symbol);
      if (s) name = `${s.symbol} — ${s.name}`;
    }

    state.portfolio = await apiPost("/api/portfolio", {
      assetType,
      symbol,
      name,
      quantity,
      unit: assetType === "gold" ? "lượng" : "cp",
      avgPrice,
      note,
    });
    e.target.reset();
    renderAll();
  });

  document.getElementById("alertForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.user) {
      openAuthModal("login");
      return;
    }
    const assetType = document.getElementById("alAssetType").value;
    const symbol = document.getElementById("alSymbol").value;
    const condition = document.getElementById("alCondition").value;
    const targetPrice = Number(document.getElementById("alTargetPrice").value);
    const label =
      assetType === "gold"
        ? state.market.gold.find((x) => x.id === symbol)?.brand || symbol
        : `Cổ phiếu ${symbol}`;

    state.alerts = await apiPost("/api/alerts", { assetType, symbol, label, condition, targetPrice, enabled: true });
    e.target.reset();
    renderAll();
  });

  document.body.addEventListener("click", async (e) => {
    const starBtn = e.target.closest("[data-star]");
    if (starBtn) {
      if (!state.user) {
        openAuthModal("login");
        return;
      }
      state.watchlist = await apiPost("/api/watchlist", { symbol: starBtn.dataset.star });
      renderStockTables();
      return;
    }

    const delPf = e.target.closest("[data-del-pf]");
    if (delPf) {
      state.portfolio = await apiDelete(`/api/portfolio?id=${encodeURIComponent(delPf.dataset.delPf)}`);
      renderAll();
      return;
    }

    const delAl = e.target.closest("[data-del-al]");
    if (delAl) {
      state.alerts = await apiDelete(`/api/alerts?id=${encodeURIComponent(delAl.dataset.delAl)}`);
      renderAll();
    }
  });

  document.getElementById("refreshBtn").addEventListener("click", () => loadData(true));

  const themeBtn = document.getElementById("themeBtn");
  themeBtn.addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    themeBtn.textContent = next === "dark" ? "☀ Sáng" : "🌙 Tối";
  });

  const autoToggle = document.getElementById("autoRefreshToggle");
  const syncTimer = () => {
    if (state.refreshTimer) clearInterval(state.refreshTimer);
    if (autoToggle.checked) {
      state.refreshTimer = setInterval(() => loadData(false), 5000);
    }
  };
  autoToggle.addEventListener("change", syncTimer);
  syncTimer();
}

setupEvents();
loadData(false);
