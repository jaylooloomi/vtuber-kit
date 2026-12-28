import {avatars} from './avatars.js'
import {motions} from './motions.js'
import {start} from './render.js'
import {toggleCamera, toggleMic} from './tracking.js'

const $ = s => document.querySelector(s)
const params = new URLSearchParams(location.search)
const obs = params.get('obs') === '1'
const player = start($('canvas'))
const channel = window.BroadcastChannel && new BroadcastChannel('2am-studio')
const pages = Math.ceil(motions.length / 10)
const wrap = (n, length) => Number.isSafeInteger(n) ? ((n % length) + length) % length : 0
const number = i => String(i + 1).padStart(2, '0')
let state = {}
try { state = JSON.parse(localStorage.getItem('2am-studio')) || {} } catch {}
const favorites = new Set(Array.isArray(state.favorites) ? state.favorites : [])
let current, bank, starred = false, timer, toast
function remember() {
  if (obs) return
  try {
    localStorage.setItem('2am-studio', JSON.stringify({current, bank, favorites:[...favorites]}))
  } catch {}
}

function showList() {
  const term = $('#search').value.trim().toLowerCase()
  const list = $('#list')
  list.replaceChildren()
  avatars.forEach(({name,src,style='Q版'}, i) => {
    if (starred && !favorites.has(i)) return
    const label = [number(i), name, style].join(' ')
    if (!label.toLowerCase().includes(term)) return
    const button = document.createElement('button')
    button.dataset.id = i
    button.classList.toggle('active', i === current)
    button.title = label
    const img = new Image()
    img.loading = 'lazy'
    img.alt = ''
    img.src = src
    button.append(img, (favorites.has(i) ? '★ ' : '') + name)
    button.onclick = () => select(i)
    list.append(button)
  })
  $('#empty').hidden = !!list.childElementCount
  $('#total').textContent = list.childElementCount + ' / ' + avatars.length
}

function select(i) {
  current = wrap(i, avatars.length)
  $("#layers").href="packs/"+String(current+1).padStart(3,"0")+".zip"
  stop(false)
  const id=current
  player.select(id).catch(error=>{
    console.error(error)
    if(current===id)$("#name").textContent="角色載入失敗，請重新選擇"
  })
  $('#name').textContent = number(current) + '　' + avatars[current].name
  $('#fav').textContent = favorites.has(current) ? '★' : '☆'
  $('#fav').setAttribute('aria-pressed', favorites.has(current))
  $('#list .active')?.classList.remove('active')
  const selected = $('#list [data-id="' + current + '"]')
  selected?.classList.add('active')
  if (selected && $('#list').clientHeight) {
    const list = $('#list')
    const offset = selected.getBoundingClientRect().top - list.getBoundingClientRect().top
    if (offset < 0 || offset + selected.offsetHeight > list.clientHeight)
      list.scrollTop += offset - (list.clientHeight - selected.offsetHeight) / 2
  }
  remember()
}

function setBank(i) {
  bank = wrap(i, pages)
  $('nav').replaceChildren()
  for (let n = 0; n < pages; n++) {
    const button = document.createElement('button')
    button.textContent = number(n * 10) + '–' + Math.min(n * 10 + 10, motions.length)
    button.classList.toggle('active', n === bank)
    button.onclick = () => { setBank(n); remember() }
    $('nav').append(button)
  }
  $('#pad').replaceChildren()
  motions.slice(bank * 10, bank * 10 + 10).forEach((name, k) => {
    const button = document.createElement('button')
    const key = document.createElement('kbd')
    key.textContent = (k + 1) % 10
    button.append(key, name)
    button.onclick = () => play(bank * 10 + k)
    $('#pad').append(button)
  })
}

function publish(motion) {
  if (!obs && channel) channel.postMessage({avatar: current, motion})
}
function stop(send = true) {
  clearTimeout(timer)
  player.stop()
  $('#pad .active')?.classList.remove('active')
  if (send) publish(-1)
}
function play(i, send = true) {
  if (!Number.isInteger(i) || !motions[i]) return
  clearTimeout(timer)
  player.play(i)
  if (send) publish(i)
  $('#pad .active')?.classList.remove('active')
  if (Math.floor(i / 10) !== bank) setBank(Math.floor(i / 10))
  const button = $('#pad').children[i % 10]
  button.classList.add('active')
  timer = setTimeout(() => button.classList.remove('active'), 3000)
}
if (obs && channel) channel.onmessage = ({data}) => {
  if (data?.avatar === current) data.motion === -1 ? stop(false) : play(data.motion, false)
}

$('#search').oninput = showList
$('#stars').onclick = () => {
  starred = !starred
  $('#stars').setAttribute('aria-pressed', starred)
  $('#stars').textContent = starred ? '★' : '☆'
  showList()
}
$('#fav').onclick = () => {
  if (favorites.has(current)) favorites.delete(current)
  else favorites.add(current)
  showList()
  select(current)
}
$('#prev').onclick = () => select(current - 1)
$('#next').onclick = () => select(current + 1)
$('#camera').onclick = () => toggleCamera($('#camera'))
$('#mic').onclick = () => toggleMic($('#mic'))
$('#stop').onclick = () => stop()
$('#help').onclick = () => $('dialog').showModal()
function clean() {
  if (!$("#list").childElementCount && obs) showList()
  document.documentElement.classList.toggle('clean')
}
$('#expand').onclick = clean
$('canvas').ondblclick = clean
for (const b of $('#colors').children) b.onclick = () => {
  $('#stage').dataset.color = b.dataset.bg
  $('#colors .active')?.classList.remove('active')
  b.classList.add('active')
}
$('#colors button').click()
$('#copy').onclick = async () => {
  const url = new URL(location.pathname, location.origin)
  url.search = new URLSearchParams({obs:1, avatar:current + 1, bank:bank + 1})
  try {
    await navigator.clipboard.writeText(url.href)
    const status = $('[role=status]')
    status.hidden = false
    status.textContent = '已複製！OBS 瀏覽器來源請設為 640 × 800'
    clearTimeout(toast)
    toast = setTimeout(() => status.hidden = true, 3200)
  } catch {
    prompt('複製 OBS 來源網址（640 × 800）', url.href)
  }
}
document.addEventListener('keydown', e => {
  if (e.isComposing || e.repeat || e.altKey || e.ctrlKey || e.metaKey || $('dialog').open || e.target.matches('input')) return
  const key = e.key.toLowerCase()
  if (/^[0-9]$/.test(key)) play(bank * 10 + ((Number(key) + 9) % 10))
  else if (key === 'escape') {demo(false);stop()}
  else if (key === 'arrowleft' || key === 'arrowright') select(current + (key === 'arrowleft' ? -1 : 1))
  else if (key === '[' || key === ']') {
    setBank(bank + (key === '[' ? -1 : 1))
    remember()
  } else if (key === 'c') $('#camera').click()
  else if (key === 'm') $('#mic').click()
  else if (key === 't') clean()
  else return
  e.preventDefault()
})

$('#count').textContent = motions.length
setBank(params.has('bank') ? Number(params.get('bank')) - 1 : obs ? 0 : state.bank)
if (!obs) showList()
select(params.has('avatar') ? Number(params.get('avatar')) - 1 : obs ? 0 : state.current)

function demo(on){
  player.demo(on)
  $('#demo').textContent=on?'結束試播':'骨架試播'
  $('#demo').setAttribute('aria-pressed',String(on))
}
$('#demo').onclick=()=>demo($('#demo').getAttribute('aria-pressed')!=='true')
for(const id of ['#camera','#mic','#stop'])$(id).addEventListener('click',()=>demo(false))
