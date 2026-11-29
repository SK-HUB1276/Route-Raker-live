import type { LucideIcon } from 'lucide-react'

function HeroArt() {
  return (
    <div className="hero-art" aria-hidden="true">
      <svg viewBox="0 0 477 168" fill="none" preserveAspectRatio="xMaxYMid slice">
        <path d="M33 152h83l47-47h96l57-57h161M98 169l70-70h72l53-53h184M211 168l34-34h77l33-33h122" stroke="currentColor" opacity=".43" />
        <path d="M80 168l51-51h86l67-67h51l39-39h103" stroke="currentColor" />
        <path d="M131 168l24-24h127l60-60h135" stroke="currentColor" opacity=".65" />
        <g fill="#101e3a" stroke="currentColor" strokeWidth="1.5">
          <circle cx="131" cy="117" r="3.5" /><circle cx="217" cy="117" r="4" /><circle cx="284" cy="50" r="4" />
          <circle cx="335" cy="50" r="3.5" /><circle cx="374" cy="11" r="3" />
          <circle cx="342" cy="84" r="4.5" opacity=".75" /><circle cx="416" cy="84" r="3" opacity=".75" />
          <circle cx="322" cy="134" r="3" opacity=".55" /><circle cx="392" cy="101" r="3" opacity=".55" />
        </g>
      </svg>
    </div>
  )
}

export function PageHero({ icon: Icon, eyebrow, title, description }: { icon: LucideIcon; eyebrow: string; title: string; description: string }) {
  return (
    <section className="overview-hero" aria-labelledby="page-title">
      <HeroArt />
      <div className="hero-content">
        <p className="hero-eyebrow"><Icon className="size-3.5" aria-hidden="true" /> {eyebrow}</p>
        <h1 id="page-title">{title}</h1>
        <p className="hero-description">{description}</p>
      </div>
    </section>
  )
}
