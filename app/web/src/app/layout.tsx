import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: "AML Investigator",
  description: "Triage anti-money-laundering alerts with cited evidence",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full">
      <body className="flex min-h-full flex-col">
        <header className="border-b border-stone-200 bg-white">
          <div className="mx-auto flex h-12 max-w-[1600px] items-center gap-6 px-4">
            <Link href="/" className="font-semibold tracking-tight">
              AML Investigator
            </Link>
            <span className="text-xs text-stone-500">
              Synthetic data. Every claim links to the evidence it rests on.
            </span>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1600px] flex-1 px-4 py-4">{children}</main>
      </body>
    </html>
  );
}
