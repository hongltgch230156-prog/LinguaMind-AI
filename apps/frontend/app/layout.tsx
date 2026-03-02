import './globals.css';
import { ReactNode } from 'react';

export const metadata = {
  title: 'LinguaMind AI',
  description: 'Context-aware AI translation system',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
