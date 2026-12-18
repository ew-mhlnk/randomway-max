/* frontend/app/layout.tsx */
import type { Metadata } from 'next';
import './globals.css';
import { TelegramProvider } from './providers/TelegramProvider';
import Script from 'next/script'; // 🚀 Импортируем оптимизатор скриптов Next.js

export const metadata: Metadata = {
  title: 'RandomWay — честные розыгрыши',
  description: 'Платформа для проведения розыгрышей в Telegram',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className="dark">
      <head>
        {/* 🚀 ЛЕЧЕНИЕ iOS: Гарантируем загрузку SDK до выполнения любого React-кода */}
        <Script 
          src="https://telegram.org/js/telegram-web-app.js" 
          strategy="beforeInteractive" 
        />
        <script
          dangerouslySetInnerHTML={{
            __html: `
              try {
                var tg = window.Telegram && window.Telegram.WebApp;
                if (tg) { tg.ready(); tg.expand(); if (tg.isFullscreen) tg.exitFullscreen(); }
              } catch(e) {}
            `,
          }}
        />
      </head>
      <body>
        <TelegramProvider>
          {children}
        </TelegramProvider>
      </body>
    </html>
  );
}