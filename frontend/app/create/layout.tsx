/* frontend/app/create/layout.tsx
 *
 * Layout для всех шагов создания розыгрыша.
 * PageHeader встроен В КАЖДЫЙ шаг отдельно (чтобы заголовок менялся),
 * поэтому здесь только фон и запоминание текущего шага.
 */

'use client';
import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { useGiveawayStore } from '@/store/useGiveawayStore';

export default function CreateLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const updateField = useGiveawayStore(s => s.updateField);

  useEffect(() => {
    // Запоминаем шаг: если приложение закроют, на главной будет «Продолжить создание»
    if (pathname && /^\/create\/step-\d+$/.test(pathname)) updateField('lastStep', pathname);
  }, [pathname, updateField]);

  return (
    <div style={{ minHeight: '100vh', background: '#0B0B0B' }}>
      {children}
    </div>
  );
}
