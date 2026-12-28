// Local capture only. Keep sensor channels independent when one input stops.
const neutral = {x:0, y:0, roll:0, left:0, right:0, gazeX:0, gazeY:0, brow:0, smile:0, round:0, tracking:false}
export const live = {...neutral, mouth:0}
let jaw = 0, volume = 0
const updateMouth = () => { live.mouth = Math.max(jaw, volume) }
const clamp = (v, low = 0) => Math.min(1, Math.max(low, v))

// One Euro filter. Increase the cutoff during fast gestures.
function channel(cutoff, beta) {
  let last, value = 0, speed = 0
  return (sample, dt) => {
    if (last === undefined) value = last = sample
    const gain = hz => 1 / (1 + 1 / (2 * Math.PI * hz * dt))
    speed += gain(1) * ((sample - last) / dt - speed)
    last = sample
    value += gain(cutoff + beta * Math.abs(speed)) * (sample - value)
    return value
  }
}

async function camera(stream, cleanup) {
  const video = document.createElement('video')
  video.muted = video.playsInline = true
  video.srcObject = stream
  cleanup.push(() => {
    video.pause()
    video.srcObject = null
    Object.assign(live, neutral)
    jaw = 0
    updateMouth()
  })
  await video.play()
  const {FilesetResolver, FaceLandmarker} = await import('./vendor/mediapipe/vision_bundle.mjs')
  const folder = new URL('./vendor/mediapipe/', import.meta.url).href
  const files = await FilesetResolver.forVisionTasks(folder + 'wasm')
  const tracker = await FaceLandmarker.createFromOptions(files, {
    baseOptions: {modelAssetPath: folder + 'face_landmarker.task'},
    runningMode: 'VIDEO', numFaces: 1,
    outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true
  })
  cleanup.push(() => tracker.close())
  const x = channel(2, 2), y = channel(2, 2), mouth = channel(5, 3)
  const left=channel(10,4), right=channel(10,4), roll=channel(3,2)
  const gazeX=channel(3,2), gazeY=channel(3,2)
  const brow=channel(4,2), smile=channel(5,3), round=channel(5,3)
  let previous = -100, frame = -1
  return time => {
    if (time - previous < 33 || video.readyState < 2 || frame === video.currentTime) return
    const dt = Math.min(0.2, (time - previous) / 1000)
    previous = time
    frame = video.currentTime
    const face = tracker.detectForVideo(video, time)
    const m = face.facialTransformationMatrixes[0]?.data
    const scores = Object.fromEntries((face.faceBlendshapes[0]?.categories || [])
      .map(c => [c.categoryName, c.score]))
    live.x = x(m ? clamp(-m[8] * 1.8, -1) : 0, dt)
    live.y = y(m ? clamp(-m[9] * 2, -1) : 0, dt)
    live.tracking = !!m
    live.roll = roll(m ? clamp(m[1]*2.5,-1) : 0,dt)
    live.left = clamp((left(clamp(((scores.eyeBlinkLeft || 0)-.07)*1.65),dt)-.075)/.925)
    live.right = clamp((right(clamp(((scores.eyeBlinkRight || 0)-.07)*1.65),dt)-.075)/.925)
    // Mirrored preview. Ignore unreliable eye directions while the lids are shut.
    const horizontal = -((scores.eyeLookOutLeft || 0) + (scores.eyeLookInRight || 0)
      - (scores.eyeLookInLeft || 0) - (scores.eyeLookOutRight || 0)) * 1.7
    const vertical = ((scores.eyeLookDownLeft || 0) + (scores.eyeLookDownRight || 0)
      - (scores.eyeLookUpLeft || 0) - (scores.eyeLookUpRight || 0)) * 1.35
    if (!m || Math.max(live.left,live.right)<.6) {
      live.gazeX = gazeX(clamp(horizontal,-1),dt)
      live.gazeY = gazeY(clamp(vertical,-1),dt)
    }
    live.brow = brow(clamp((scores.browInnerUp||0)-.5*((scores.browDownLeft||0)+(scores.browDownRight||0)),-1),dt)
    live.smile = smile(clamp(((scores.mouthSmileLeft||0)+(scores.mouthSmileRight||0))*.7),dt)
    live.round = round(clamp((scores.mouthPucker||0)+(scores.mouthFunnel||0)),dt)
    jaw = mouth(clamp((scores.jawOpen || 0) * 2.2), dt)
    updateMouth()
  }
}

async function microphone(stream, cleanup) {
  const audio = new AudioContext()
  cleanup.push(() => {
    audio.close()
    volume = 0
    updateMouth()
  })
  await audio.resume()
  const analyser = audio.createAnalyser()
  analyser.fftSize = 1024
  audio.createMediaStreamSource(stream).connect(analyser)
  const samples = new Float32Array(analyser.fftSize)
  return () => {
    analyser.getFloatTimeDomainData(samples)
    let power = 0
    for (const sample of samples) power += sample * sample
    const target = clamp((Math.sqrt(power / samples.length) - .012) * 10)
    volume += (target - volume) * (target > volume ? .65 : .25)
    updateMouth()
  }
}

function device(constraints, start, name) {
  let stop
  return async button => {
    if (button.disabled) return
    if (stop) return stop()
    button.dataset.idleLabel ??= button.textContent
    let finished = false
    const cleanup = []
    let raf
    button.disabled = true
    button.textContent = '啟動中…'
    function finish(error) {
      if (finished) return
      finished = true
      cancelAnimationFrame(raf)
      window.removeEventListener('pagehide', close)
      for (const release of cleanup.splice(0)) release()
      stop = undefined
      button.disabled = false
      button.setAttribute('aria-pressed', 'false')
      button.textContent = error ? name + '失敗，重試' : button.dataset.idleLabel
      button.title = error ? '請確認 HTTPS、裝置及瀏覽器權限。' + error.message : ''
      if (error) console.warn(name, error)
    }
    const close = () => finish()
    try {
      const stream = await navigator.mediaDevices.getUserMedia(constraints)
      cleanup.push(() => stream.getTracks().forEach(track => track.stop()))
      const tick = await start(stream, cleanup)
      if (!stream.active) throw new Error('裝置已中斷')
      stream.addEventListener('inactive', close, {once: true})
      window.addEventListener('pagehide', close)
      stop = close
      button.textContent = '關閉' + name
      button.title = ''
      button.disabled = false
      button.setAttribute('aria-pressed', 'true')
      function loop(time) {
        try {
          tick(time)
          raf = requestAnimationFrame(loop)
        } catch (error) { finish(error) }
      }
      raf = requestAnimationFrame(loop)
    } catch (error) { finish(error) }
  }
}

export const toggleCamera = device({video: {width: 640, height: 480}}, camera, '鏡頭')
export const toggleMic = device({audio: true}, microphone, '麥克風')
