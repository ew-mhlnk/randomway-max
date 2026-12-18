/* frontend/app/layout.tsx */
import type { Metadata } from 'next';
import './globals.css';
import { TelegramProvider } from './providers/TelegramProvider';
import Script from 'next/script'; // 🚀 Импортируем оптимизатор скриптов Next.js

export const metadata: Metadata = {
  title: 'RandomWay — честные розыгрыши',
  description: 'Платформа для проведения розыгрышей в MAX',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" className="dark">
      <head>
        {/* MAX Bridge: загружаем до любого React-кода, чтобы window.WebApp уже был на месте */}
        <Script
          src="https://st.max.ru/js/max-web-app.js"
          strategy="beforeInteractive"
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