import type { Metadata } from "next";
import { Fraunces, Geist, Sora } from "next/font/google";
import "./globals.css";
import { GlobalFetchHandler } from "../components/GlobalFetchHandler";

const fraunces = Fraunces({
  variable: "--font-fraunces",
  subsets: ["latin"],
  axes: ["opsz"],
});

const geist = Geist({
  variable: "--font-geist",
  subsets: ["latin"],
});

const sora = Sora({
  variable: "--font-sora",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Dealmate — your top deals, personalized",
  description: "A personal deals feed curated by your agent.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${fraunces.variable} ${geist.variable} ${sora.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <GlobalFetchHandler />
        {children}
      </body>
    </html>
  );
}
