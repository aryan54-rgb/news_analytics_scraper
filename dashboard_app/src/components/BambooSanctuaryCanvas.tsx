import { useEffect, useRef } from 'react'

interface BambooSanctuaryCanvasProps {
  theme: 'light' | 'dark'
  isRunning: boolean
}

interface Petal {
  x: number
  y: number
  vx: number
  vy: number
  size: number
  angle: number
  spin: number
  hueShift: number
  opacity: number
}

interface Firefly {
  x: number
  y: number
  phase: number
  speed: number
  radius: number
}

interface Stalk {
  xRatio: number
  width: number
  lean: number
  phase: number
  depth: number
  segments: number
}

const STALKS: Stalk[] = [
  { xRatio: 0.72, width: 8, lean: -14, phase: 0.2, depth: 0.45, segments: 5 },
  { xRatio: 0.79, width: 12, lean: 10, phase: 1.4, depth: 0.75, segments: 6 },
  { xRatio: 0.85, width: 7, lean: -8, phase: 2.3, depth: 0.35, segments: 5 },
  { xRatio: 0.90, width: 14, lean: 16, phase: 0.9, depth: 0.9, segments: 6 },
  { xRatio: 0.96, width: 10, lean: -12, phase: 3.1, depth: 0.6, segments: 5 },
]

export default function BambooSanctuaryCanvas({ theme, isRunning }: BambooSanctuaryCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const isMobile = window.innerWidth < 640

    let width = 0
    let height = 0
    let rafId = 0
    let visible = true
    const pointer = { x: -999, y: -999, active: false, energy: 0 }

    function resize() {
      if (!canvas) return
      const rect = canvas.getBoundingClientRect()
      const dpr = Math.min(window.devicePixelRatio || 1, 2)
      width = rect.width
      height = rect.height
      canvas.width = Math.max(1, Math.floor(width * dpr))
      canvas.height = Math.max(1, Math.floor(height * dpr))
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0)
    }

    resize()

    const petalCount = isMobile ? 12 : 24
    const petals: Petal[] = Array.from({ length: petalCount }, () => ({
      x: Math.random() * (width || 1600),
      y: Math.random() * (height || 340),
      vx: -0.35 - Math.random() * 0.45,
      vy: 0.22 + Math.random() * 0.32,
      size: 4 + Math.random() * 4.5,
      angle: Math.random() * Math.PI * 2,
      spin: (Math.random() - 0.5) * 0.025,
      hueShift: Math.random(),
      opacity: 0.45 + Math.random() * 0.45,
    }))

    const fireflies: Firefly[] = Array.from({ length: isMobile ? 8 : 16 }, () => ({
      x: Math.random(),
      y: 0.15 + Math.random() * 0.72,
      phase: Math.random() * Math.PI * 2,
      speed: 0.015 + Math.random() * 0.02,
      radius: 1.5 + Math.random() * 2,
    }))

    const handleMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect()
      pointer.x = e.clientX - rect.left
      pointer.y = e.clientY - rect.top
      pointer.active = pointer.x >= 0 && pointer.x <= rect.width && pointer.y >= 0 && pointer.y <= rect.height
      if (pointer.active) pointer.energy = 1
    }

    const handleLeave = () => {
      pointer.active = false
    }

    window.addEventListener('resize', resize)
    window.addEventListener('pointermove', handleMove, { passive: true })
    window.addEventListener('pointerleave', handleLeave)

    const observer = new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? true
      },
      { threshold: 0.05 },
    )
    observer.observe(canvas)

    const drawBamboo = (time: number) => {
      const dark = theme === 'dark'
      for (const s of STALKS) {
        const baseX = width * s.xRatio
        const pointerDist = pointer.active ? Math.abs(pointer.x - baseX) : 999
        const windPush =
          pointerDist < 140
            ? ((pointer.x - baseX > 0 ? -1 : 1) * (1 - pointerDist / 140) * 14 * pointer.energy)
            : 0
        const sway = Math.sin(time * 0.0009 + s.phase) * (5 + s.depth * 4) + windPush

        const alpha = dark ? 0.16 + s.depth * 0.22 : 0.12 + s.depth * 0.18
        ctx.strokeStyle = dark
          ? `rgba(72, 181, 148, ${alpha})`
          : `rgba(14, 102, 79, ${alpha})`
        ctx.lineWidth = s.width
        ctx.lineCap = 'butt'

        const segH = height / s.segments
        for (let i = 0; i < s.segments; i++) {
          const t0 = i / s.segments
          const t1 = (i + 1) / s.segments
          const x0 = baseX + (s.lean + sway) * (1 - t0) * 0.7
          const y0 = height - i * segH
          const x1 = baseX + (s.lean + sway) * (1 - t1) * 0.7
          const y1 = height - (i + 1) * segH + 2.5

          ctx.beginPath()
          ctx.moveTo(x0, y0)
          ctx.lineTo(x1, y1)
          ctx.stroke()

          // Bamboo node ring
          ctx.fillStyle = dark
            ? `rgba(172, 227, 208, ${alpha * 1.1})`
            : `rgba(15, 58, 47, ${alpha * 1.2})`
          ctx.fillRect(x1 - s.width * 0.62, y1 - 1.5, s.width * 1.24, 2)

          // Graceful bamboo leaf tufts on upper joints
          if (i >= 2 && (i + Math.round(s.phase)) % 2 === 0) {
            ctx.save()
            ctx.translate(x1, y1)
            ctx.rotate((i % 2 === 0 ? -0.45 : 0.45) + sway * 0.01)
            ctx.fillStyle = dark
              ? `rgba(119, 206, 178, ${alpha * 0.85})`
              : `rgba(23, 127, 99, ${alpha * 0.9})`
            ctx.beginPath()
            ctx.ellipse(i % 2 === 0 ? -16 : 16, -2, 16, 3.2, i % 2 === 0 ? -0.25 : 0.25, 0, Math.PI * 2)
            ctx.fill()
            ctx.beginPath()
            ctx.ellipse(i % 2 === 0 ? -11 : 11, 5, 12, 2.5, i % 2 === 0 ? -0.55 : 0.55, 0, Math.PI * 2)
            ctx.fill()
            ctx.restore()
          }
        }
      }
    }

    const drawTeaHouseGlow = (time: number) => {
      const dark = theme === 'dark'
      // Hanging paper lantern silhouette in the far-right sanctuary corner
      const lx = width * 0.935
      const ly = 54 + Math.sin(time * 0.0014) * 2
      const pulse = (isRunning ? 1.18 : 1) + Math.sin(time * 0.0025) * 0.08

      const glow = ctx.createRadialGradient(lx, ly, 4, lx, ly, 86 * pulse)
      glow.addColorStop(0, dark ? 'rgba(229, 189, 106, 0.34)' : 'rgba(215, 160, 62, 0.22)')
      glow.addColorStop(0.5, dark ? 'rgba(234, 122, 128, 0.14)' : 'rgba(234, 122, 128, 0.10)')
      glow.addColorStop(1, 'rgba(0, 0, 0, 0)')
      ctx.fillStyle = glow
      ctx.beginPath()
      ctx.arc(lx, ly, 86 * pulse, 0, Math.PI * 2)
      ctx.fill()

      // Lantern cord & warm body
      ctx.strokeStyle = dark ? 'rgba(220, 217, 204, 0.35)' : 'rgba(32, 43, 39, 0.28)'
      ctx.lineWidth = 1.25
      ctx.beginPath()
      ctx.moveTo(lx, 0)
      ctx.lineTo(lx, ly - 13)
      ctx.stroke()

      ctx.fillStyle = dark ? 'rgba(241, 217, 162, 0.78)' : 'rgba(232, 116, 124, 0.55)'
      ctx.beginPath()
      ctx.ellipse(lx, ly, 9.5, 13, 0, 0, Math.PI * 2)
      ctx.fill()

      ctx.fillStyle = dark ? 'rgba(32, 43, 39, 0.85)' : 'rgba(32, 43, 39, 0.5)'
      ctx.fillRect(lx - 5.5, ly - 14, 11, 2.5)
      ctx.fillRect(lx - 5.5, ly + 11.5, 11, 2.5)
    }

    const drawLiquidMist = () => {
      if (!pointer.active || pointer.energy <= 0.02) return
      const dark = theme === 'dark'
      const mist = ctx.createRadialGradient(pointer.x, pointer.y, 4, pointer.x, pointer.y, 135)
      mist.addColorStop(
        0,
        dark
          ? `rgba(119, 206, 178, ${0.18 * pointer.energy})`
          : `rgba(234, 122, 128, ${0.15 * pointer.energy})`,
      )
      mist.addColorStop(
        0.55,
        dark
          ? `rgba(234, 122, 128, ${0.07 * pointer.energy})`
          : `rgba(72, 181, 148, ${0.08 * pointer.energy})`,
      )
      mist.addColorStop(1, 'rgba(0, 0, 0, 0)')
      ctx.fillStyle = mist
      ctx.beginPath()
      ctx.arc(pointer.x, pointer.y, 135, 0, Math.PI * 2)
      ctx.fill()
    }

    const drawPetalsAndMotes = (time: number, step: boolean) => {
      const dark = theme === 'dark'
      for (const f of fireflies) {
        if (step) f.phase += f.speed
        const fx = f.x * width
        const fy = f.y * height + Math.sin(f.phase) * 6
        const alpha = 0.25 + (Math.sin(f.phase * 1.4) + 1) * 0.25
        ctx.fillStyle = dark
          ? `rgba(241, 217, 162, ${alpha})`
          : `rgba(193, 134, 34, ${alpha * 0.65})`
        ctx.beginPath()
        ctx.arc(fx, fy, f.radius, 0, Math.PI * 2)
        ctx.fill()
      }

      for (const p of petals) {
        if (step) {
          // Gentle pointer wind deflection
          if (pointer.active) {
            const dx = p.x - pointer.x
            const dy = p.y - pointer.y
            const dist = Math.hypot(dx, dy)
            if (dist < 110 && dist > 1) {
              const force = (1 - dist / 110) * 0.45
              p.vx += (dx / dist) * force
              p.vy += (dy / dist) * force * 0.6
            }
          }
          p.vx *= 0.985
          p.vx -= 0.012
          p.vy = p.vy * 0.985 + 0.006
          p.x += p.vx + Math.sin(time * 0.0012 + p.angle) * 0.2
          p.y += p.vy
          p.angle += p.spin

          if (p.x < -20 || p.y > height + 20) {
            p.x = width * (0.45 + Math.random() * 0.6)
            p.y = -12
            p.vx = -0.35 - Math.random() * 0.45
            p.vy = 0.25 + Math.random() * 0.3
          }
        }

        ctx.save()
        ctx.translate(p.x, p.y)
        ctx.rotate(p.angle)
        ctx.fillStyle =
          p.hueShift > 0.4
            ? `rgba(243, 158, 160, ${p.opacity})`
            : `rgba(252, 227, 225, ${p.opacity * (dark ? 0.8 : 0.95)})`
        ctx.beginPath()
        ctx.moveTo(0, -p.size)
        ctx.bezierCurveTo(p.size * 0.9, -p.size * 0.4, p.size * 0.7, p.size * 0.8, 0, p.size)
        ctx.bezierCurveTo(-p.size * 0.7, p.size * 0.8, -p.size * 0.9, -p.size * 0.4, 0, -p.size)
        ctx.fill()
        ctx.restore()
      }
    }

    const renderFrame = (time: number, step: boolean) => {
      ctx.clearRect(0, 0, width, height)
      if (!pointer.active && pointer.energy > 0) {
        pointer.energy = Math.max(0, pointer.energy - 0.03)
      }
      drawLiquidMist()
      drawBamboo(time)
      drawTeaHouseGlow(time)
      drawPetalsAndMotes(time, step)
    }

    if (reducedMotion) {
      renderFrame(0, false)
    } else {
      const tick = (time: number) => {
        if (visible && !document.hidden) {
          renderFrame(time, true)
        }
        rafId = requestAnimationFrame(tick)
      }
      rafId = requestAnimationFrame(tick)
    }

    return () => {
      cancelAnimationFrame(rafId)
      observer.disconnect()
      window.removeEventListener('resize', resize)
      window.removeEventListener('pointermove', handleMove)
      window.removeEventListener('pointerleave', handleLeave)
    }
  }, [theme, isRunning])

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 h-full w-full"
    />
  )
}
