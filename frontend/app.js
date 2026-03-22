// Kiroダッシュボード フロントエンド
// デプロイ後、API_BASE_URLをAPI GatewayのURLに書き換えてください
const API_BASE_URL = "https://xxxxxxxxxx.execute-api.ap-northeast-1.amazonaws.com/prod";

let chart = null;
let userNameMap = {};

// ユーザーごとの色を管理
const USER_COLORS = [
  "#4361ee", "#e74c3c", "#2ecc71", "#f39c12",
  "#9b59b6", "#1abc9c", "#e67e22", "#3498db",
  "#e91e63", "#00bcd4", "#8bc34a", "#ff5722",
];

/**
 * ユーザーIDを表示名に変換する。マッピングがなければIDをそのまま返す
 * @param {string} userId - ユーザーID
 * @returns {string} 表示名
 */
function resolveUserName(userId) {
  return userNameMap[userId] || userId;
}

/**
 * 初期表示時に直近7日間の日付をセットする
 */
function initDates() {
  const today = new Date();
  const weekAgo = new Date(today);
  weekAgo.setDate(today.getDate() - 7);

  document.getElementById("endDate").value = formatDate(today);
  document.getElementById("startDate").value = formatDate(weekAgo);
}

/**
 * DateオブジェクトをYYYY-MM-DD形式に変換する
 * @param {Date} date - 変換対象の日付
 * @returns {string} YYYY-MM-DD形式の文字列
 */
function formatDate(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/**
 * APIからデータを取得して画面を更新する
 */
async function fetchData() {
  const startDate = document.getElementById("startDate").value;
  const endDate = document.getElementById("endDate").value;
  const btn = document.getElementById("fetchBtn");

  if (!startDate || !endDate) {
    alert("開始日と終了日を入力してください");
    return;
  }

  btn.disabled = true;
  btn.textContent = "取得中...";

  try {
    const url = `${API_BASE_URL}/activity?start_date=${startDate}&end_date=${endDate}`;
    const response = await fetch(url);

    if (!response.ok) {
      throw new Error(`API エラー: ${response.status}`);
    }

    const result = await response.json();
    const data = result.data || [];
    userNameMap = result.userNames || {};

    updateChart(data);
    updateTable(data);
  } catch (error) {
    console.error("データ取得エラー:", error);
    const tbody = document.querySelector("#dataTable tbody");
    tbody.innerHTML = `<tr><td colspan="7" class="error">データの取得に失敗しました: ${error.message}</td></tr>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "データ取得";
  }
}

/**
 * Chart.jsでユーザーごとのクレジット消費量推移グラフを描画する
 * @param {Array} data - APIから取得したデータ配列
 */
function updateChart(data) {
  const chartType = document.getElementById("chartType").value;

  // ユーザーごと・日付ごとにデータを集計
  const userMap = {};
  const dateSet = new Set();

  data.forEach(item => {
    const userId = item.UserId || "unknown";
    const date = item.Date || "";
    const credits = Number(item.CreditsUsed) || 0;

    dateSet.add(date);
    if (!userMap[userId]) {
      userMap[userId] = {};
    }
    // 同一ユーザー・同一日付のクレジットを合算（クライアント種別が複数ある場合）
    userMap[userId][date] = (userMap[userId][date] || 0) + credits;
  });

  const dates = Array.from(dateSet).sort();
  const userIds = Object.keys(userMap).sort();

  // データセットを構築
  const datasets = userIds.map((userId, index) => {
    const color = USER_COLORS[index % USER_COLORS.length];
    return {
      label: resolveUserName(userId),
      data: dates.map(date => userMap[userId][date] || 0),
      borderColor: color,
      backgroundColor: chartType === "bar" ? color + "80" : color + "20",
      tension: 0,
      fill: false,
    };
  });

  // 既存チャートがあれば破棄
  if (chart) {
    chart.destroy();
  }

  const ctx = document.getElementById("creditsChart").getContext("2d");
  chart = new Chart(ctx, {
    type: chartType,
    data: { labels: dates, datasets: datasets },
    options: {
      responsive: true,
      plugins: {
        title: {
          display: true,
          text: "ユーザーごとのデイリークレジット消費量",
          font: { size: 16 },
        },
        legend: { position: "bottom" },
      },
      scales: {
        x: { title: { display: true, text: "日付" } },
        y: {
          title: { display: true, text: "クレジット消費量" },
          beginAtZero: true,
        },
      },
    },
  });
}

/**
 * テーブルにデータを表示する
 * @param {Array} data - APIから取得したデータ配列
 */
function updateTable(data) {
  const tbody = document.querySelector("#dataTable tbody");

  if (!data || data.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="loading">データがありません</td></tr>';
    return;
  }

  // 日付降順でソート
  const sorted = [...data].sort((a, b) => {
    const dateCompare = (b.Date || "").localeCompare(a.Date || "");
    if (dateCompare !== 0) return dateCompare;
    return (a.UserId || "").localeCompare(b.UserId || "");
  });

  tbody.innerHTML = sorted.map(item => {
    const displayName = resolveUserName(item.UserId || "");
    return `
    <tr>
      <td>${item.Date || ""}</td>
      <td title="${item.UserId || ""}">${displayName}</td>
      <td>${item.ClientType || ""}</td>
      <td>${item.SubscriptionTier || ""}</td>
      <td>${item.CreditsUsed || 0}</td>
      <td>${item.TotalMessages || 0}</td>
      <td>${item.ChatConversations || 0}</td>
    </tr>`;
  }).join("");
}

// 初期化
initDates();
