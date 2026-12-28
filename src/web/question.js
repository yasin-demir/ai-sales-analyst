// Soru ekranı: soruyu Python'a yollar, dönen cümleyi, aylık hakediş tablosunu ve düğmeleri gösterir. Hesap yapmaz.
// Şimdilik tarayıcının yerel deposunda durur; e-postayla giriş bağlanırken çereze taşınması konuşulacak.
const TOKEN_KEY = 'luma-token';
const FAILED = 'Bir sorun oldu. Birazdan yeniden dener misiniz?';

const form = document.getElementById('question-form');
const input = document.getElementById('question');
const button = document.getElementById('ask');
const answers = document.getElementById('answers');

// Sayfa yeni açıldığında ekranda eski soru yoktur; modele de eski sorular gitmesin.
let newConversation = true;

// Tarayıcıda token yoksa Python'dan yeni bir oturum iste (POST /v1/sessions).
async function getToken() {
  const saved = localStorage.getItem(TOKEN_KEY);
  if (saved) return saved;
  const response = await fetch('/v1/sessions', { method: 'POST' });
  if (!response.ok) throw new Error('session');
  const session = await response.json();
  localStorage.setItem(TOKEN_KEY, session.access_token);
  return session.access_token;
}

// Soruyu token'la birlikte yolla (POST /v1/trendyol/questions).
async function sendQuestion(question) {
  return fetch('/v1/trendyol/questions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${await getToken()}` },
    body: JSON.stringify({ question, new_conversation: newConversation }),
  });
}

// Cevabın cümlesini ve düğmelerini ya da Python'un hazır hata cümlesini döndür.
async function ask(question) {
  let response = await sendQuestion(question);
  if (response.status === 401) { // oturumun süresi dolmuş: yeni oturumla bir kez daha dene
    localStorage.removeItem(TOKEN_KEY);
    newConversation = true;
    response = await sendQuestion(question);
  }
  const body = await response.json();
  if (response.ok) {
    newConversation = false;
    return { ok: true, text: body.text, buttons: body.buttons, selection: body.selection };
  }
  // Yalnızca "code" taşıyan hatalar kullanıcı için yazılmış Türkçe cümledir.
  return { ok: false, text: body.code ? body.detail : FAILED };
}

// Soruyu ve cevabın yazılacağı yeri ekranın altına ekle. textContent: metin asla HTML olarak çalışmaz.
function addTurn(question) {
  const turn = document.createElement('section');
  const asked = document.createElement('p');
  const answer = document.createElement('p');
  asked.className = 'asked';
  answer.className = 'answer';
  asked.textContent = question;
  answer.textContent = 'Hesaplıyorum…';
  turn.append(asked, answer);
  answers.append(turn);
  turn.scrollIntoView({ block: 'nearest' });
  return answer;
}

const MONTHS = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık'];

// "Ay ay elime ne geçti?" cevabının tablosu: her satır bir ay. Rakamlar Python'dan hazır gelir (selection.answer).
function addMonthTable(answer, selection) {
  if (selection?.kind !== 'trend' || selection.answer[0]?.metric !== 'payout') return;
  const table = document.createElement('table');
  const severalYears = new Set(selection.answer.map((figure) => figure.label.slice(0, 4))).size > 1;
  const addRow = (section, tag, month, amount) => {
    const row = section.insertRow();
    for (const [text, name, scope] of [[month, 'th', tag], [amount, tag === 'col' ? 'th' : 'td', tag === 'col' ? tag : '']]) {
      const cell = document.createElement(name);
      cell.textContent = text;
      if (scope) cell.scope = scope;
      row.append(cell);
    }
  };
  addRow(table.createTHead(), 'col', 'Ay', 'Elinize geçen');
  const rows = table.createTBody();
  for (const { label, value } of selection.answer) { // label: "2026-11"
    const [year, month] = label.split('-');
    const amount = value === null ? 'Kayıt yok' // ekstrede o ay hiç satır yok: 0 TL değil
      : `${value.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace('-', '−')} TL`;
    addRow(rows, 'row', MONTHS[month - 1] + (severalYears ? ` ${year}` : ''), amount);
  }
  answer.after(table);
}

// Sonraki soru düğmeleri. Basınca üstündeki yazı yeni soru olarak gider, Ayşe yazmış gibi.
function addButtons(answer, buttons, question) {
  // İki düğme gösterilmez: dosya yükleme (ekranı henüz yok) ve az önce sorulan sorunun aynısı (aynı cevabı getirir).
  const usable = buttons.filter((item) => item.action !== 'upload_file' && item.label !== question);
  if (!usable.length) return;
  const row = document.createElement('div');
  row.className = 'next';
  for (const item of usable) {
    const next = document.createElement('button');
    next.type = 'button';
    next.textContent = item.label;
    next.addEventListener('click', () => submitQuestion(item.label));
    row.append(next);
  }
  answer.after(row);
}

// Cevap beklenirken hiçbir düğmeye basılamasın: aynı anda tek soru gider.
function setWaiting(waiting) {
  for (const item of document.querySelectorAll('button')) item.disabled = waiting;
}

async function submitQuestion(question) {
  if (button.disabled) return;
  const oldButtons = answers.querySelector('.next');
  setWaiting(true);
  const answer = addTurn(question);
  try {
    const result = await ask(question);
    answer.textContent = result.text;
    if (result.ok) {
      if (input.value.trim() === question) input.value = '';
      // Düğmeler son cevaba göre anlam taşır ("Ekim ile kasımı karşılaştır": neyi?); eskiler kalkar.
      oldButtons?.remove();
      addButtons(answer, result.buttons, question);
      addMonthTable(answer, result.selection); // cümlenin altına, düğmelerin üstüne
    }
  } catch {
    answer.textContent = FAILED;
  } finally {
    setWaiting(false);
    answer.parentElement.scrollIntoView({ block: 'nearest' });
  }
}

form.addEventListener('submit', (event) => {
  event.preventDefault(); // tarayıcı sayfayı yeniden yüklemesin
  const question = input.value.trim();
  if (question) submitQuestion(question);
});
