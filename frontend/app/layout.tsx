import { Analytics } from '@vercel/analytics/next'
import { GeistSans } from 'geist/font/sans'
import { GeistMono } from 'geist/font/mono'
import type { Metadata, Viewport } from 'next'
import { DashboardShell } from '@/components/dashboard-shell'
import './globals.css'

export const metadata: Metadata = {
  title: { default: 'Network Overview | RouteRanker', template: '%s | RouteRanker' },
  description: 'RouteRanker is a transit intelligence workspace for monitoring service, ridership, and route productivity.',
}

export const viewport: Viewport = {
  colorScheme: 'dark',
  themeColor: '#0a101d',
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en" className="dark">
      <body className={`${GeistSans.variable} ${GeistMono.variable} antialiased`}>
        <DashboardShell>{children}</DashboardShell>
        {process.env.NODE_ENV === 'production' && <Analytics />}
      </body>
    </html>
  )
}
