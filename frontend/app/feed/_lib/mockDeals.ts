import type { CanonicalDeal } from "./types";

// Mock deals shaped like canonical deal JSON v1 (API spec §3.3 example).
// lib/api.ts serves these today; lib/mappers.ts converts to DealUI.

const MERCHANTS = {
  amazon: { id: "amazon", name: "Amazon", domain: "amazon.com", trust_tier: "verified" as const },
  bestbuy: { id: "bestbuy", name: "Best Buy", domain: "bestbuy.com", trust_tier: "verified" as const },
  nike: { id: "nike", name: "Nike", domain: "nike.com", trust_tier: "verified" as const },
  rei: { id: "rei", name: "REI", domain: "rei.com", trust_tier: "known" as const },
  williamssonoma: { id: "williamssonoma", name: "Williams Sonoma", domain: "williams-sonoma.com", trust_tier: "known" as const },
};

function deal(
  id: string,
  m: keyof typeof MERCHANTS,
  title: string,
  category: string,
  current: string,
  list: string | null,
  image: string,
  opts: Partial<{
    attributes: string[];
    expires_at: string;
    show_expiry: boolean;
    saves: number;
    why: string;
    saved: boolean;
    hidden: boolean;
  }> = {},
): CanonicalDeal {
  const discount =
    list && parseFloat(list) > parseFloat(current)
      ? Math.round((1 - parseFloat(current) / parseFloat(list)) * 100)
      : null;
  return {
    schema_version: 1,
    deal_id: id,
    canonical_url: `https://www.${MERCHANTS[m].domain}/dp/${id}`,
    status: "published",
    merchant: MERCHANTS[m],
    title,
    description: null,
    brand: null,
    image_url: image,
    image_width: 800,
    image_height: 600,
    category,
    attributes: opts.attributes ?? [],
    price: {
      current,
      currency: "USD",
      list,
      discount_pct: discount,
      shipping: "free",
      coupon_code: null,
      historic_low: null,
    },
    availability: "in_stock",
    expires_at: opts.expires_at ?? null,
    show_expiry: opts.show_expiry ?? false,
    stats: { saves: opts.saves ?? 0, votes: 0, hides: 0, opens: 0 },
    why_for_you: { display: opts.why ?? `${category} · ${MERCHANTS[m].name}` },
    viewer_state: { saved: opts.saved ?? false, voted: false, hidden: opts.hidden ?? false, opened_at: null },
    published_at: "2026-08-05T14:00:00Z",
  };
}

const soon = new Date(Date.now() + 6 * 3600 * 1000).toISOString(); // 6h from now
const in12h = new Date(Date.now() + 12 * 3600 * 1000).toISOString();
const in2d = new Date(Date.now() + 2 * 86400 * 1000).toISOString();

export const MOCK_DEALS: CanonicalDeal[] = [
  deal("kb-q1pro", "bestbuy", "Keychron Q1 Pro Mechanical Keyboard — Fully Assembled Knob", "electronics.keyboard", "129.00", "224.00",
    "https://images.unsplash.com/photo-1589578228447-e1a4e481c6c8?q=80&w=800&auto=format&fit=crop",
    { attributes: ["wireless", "mechanical"], expires_at: soon, show_expiry: true, saves: 124, why: "Keyboards · Keychron · Under $150" }),
  deal("shoe-vaporfly3", "nike", "Nike Vaporfly 3 — Men's Road Racing Shoes Electric Pink", "apparel.shoes", "164.00", "252.00",
    "https://images.unsplash.com/photo-1542291026-7eec264c27ff?q=80&w=800&auto=format&fit=crop",
    { attributes: ["running"], expires_at: in2d, show_expiry: true, saves: 58, saved: true, why: "Running · Nike · Under $200" }),
  deal("mon-u3223qe", "amazon", "Dell UltraSharp 32 4K USB-C Hub Monitor — U3223QE", "electronics.monitor", "379.00", "759.00",
    "https://images.unsplash.com/photo-1527443224154-c4a3942d3acf?q=80&w=800&auto=format&fit=crop",
    { attributes: ["4k", "32-inch"], saves: 89, why: "Monitors · 4K · Historic low" }),
  deal("coffee-encore", "williamssonoma", "Baratza Encore Conical Burr Coffee Grinder — Matte Black", "home.kitchen", "129.00", "179.00",
    "https://images.unsplash.com/photo-1447933601403-0c6688de566e?q=80&w=800&auto=format&fit=crop",
    { attributes: ["burr-grinder"], saves: 41, why: "Coffee · Under $150" }),
  deal("bag-atmos65", "rei", "Osprey Atmos AG 65 Backpack — Mythical Green Extended Fit", "outdoors.camping", "176.00", "320.00",
    "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?q=80&w=800&auto=format&fit=crop",
    { attributes: ["65l"], saves: 33, why: "Travel · REI anniversary" }),
  deal("audio-xm5", "bestbuy", "Sony WH-1000XM5 Wireless Noise Canceling Headphones", "electronics.audio", "278.00", "399.00",
    "https://images.unsplash.com/photo-1546868871-7041f2a55e12?q=80&w=800&auto=format&fit=crop",
    { attributes: ["wireless", "noise-canceling"], expires_at: in12h, show_expiry: true, saves: 97, saved: true, why: "Audio · Sony · Ends tonight" }),
  deal("mon-27gr95qe", "amazon", "LG UltraGear 27\" OLED 240Hz Gaming Monitor 27GR95QE", "electronics.monitor", "599.00", "969.00",
    "https://images.unsplash.com/photo-1593642632823-8f785ba67e45?q=80&w=800&auto=format&fit=crop",
    { attributes: ["oled", "240hz", "27-inch"], saves: 52, why: "Monitors · OLED · Low stock" }),
  deal("coffee-aeropress", "amazon", "AeroPress Go Travel Coffee Press — 15oz with Lid", "home.kitchen", "34.00", "45.00",
    "https://images.unsplash.com/photo-1523275335684-37898b6baf30?q=80&w=800&auto=format&fit=crop",
    { attributes: ["portable"], saves: 27, why: "Coffee · Travel pick · Prime" }),
  deal("kb-k3max", "amazon", "Keychron K3 Max Low-Profile Wireless Mechanical Keyboard", "electronics.keyboard", "94.00", "134.00",
    "https://images.unsplash.com/photo-1587829741301-dc798b83add3?q=80&w=800&auto=format&fit=crop",
    { attributes: ["low-profile", "wireless"], saves: 45, why: "Keyboards · Low-profile · Under $100" }),
  deal("shoe-pegasus41", "nike", "Nike Pegasus 41 — Women's Road Running Shoes", "apparel.shoes", "98.00", "140.00",
    "https://images.unsplash.com/photo-1595950653106-6c9ebd614d3a?q=80&w=800&auto=format&fit=crop",
    { attributes: ["running"], saves: 22, why: "Running · Under $100" }),
  deal("mon-lgultrawide", "bestbuy", "LG 34\" UltraWide WQHD Curved Monitor 34WR55QC", "electronics.monitor", "349.00", "499.00",
    "https://images.unsplash.com/photo-1616763355603-9755a640a287?q=80&w=800&auto=format&fit=crop",
    { attributes: ["ultrawide", "curved"], saves: 38, why: "Monitors · Ultrawide" }),
  deal("audio-airpods4", "bestbuy", "Apple AirPods 4 with Active Noise Cancellation", "electronics.audio", "119.00", "179.00",
    "https://images.unsplash.com/photo-1600294037681-c80b4cb5b434?q=80&w=800&auto=format&fit=crop",
    { attributes: ["wireless", "noise-canceling"], expires_at: soon, show_expiry: true, saves: 210, why: "Audio · Apple · Ends in 6h" }),
  deal("kb-gmmk3", "amazon", "Glorious GMMK 3 75% Prebuilt Mechanical Keyboard", "electronics.keyboard", "119.00", "179.00",
    "https://images.unsplash.com/photo-1618384887929-16ec33fab9ef?q=80&w=800&auto=format&fit=crop",
    { attributes: ["75-percent", "hot-swap"], saves: 31, why: "Keyboards · Hot-swap" }),
  deal("camp-tent", "rei", "REI Co-op Half Dome SL 2+ Tent with Footprint", "outdoors.camping", "229.00", "329.00",
    "https://images.unsplash.com/photo-1504280390367-361c6d9f38f4?q=80&w=800&auto=format&fit=crop",
    { attributes: ["2-person"], saves: 19, why: "Camping · REI Co-op" }),
  deal("coffee-fellow", "amazon", "Fellow Stagg EKG Electric Pour-Over Kettle — Matte Black", "home.kitchen", "144.00", "165.00",
    "https://images.unsplash.com/photo-1544787219-7f47ccb76574?q=80&w=800&auto=format&fit=crop",
    { attributes: ["electric-kettle"], saves: 64, why: "Coffee · Pour-over" }),
  deal("wear-garmin", "bestbuy", "Garmin Forerunner 265 Running Smartwatch", "electronics.wearable", "349.00", "449.00",
    "https://images.unsplash.com/photo-1508685096489-7aacd43bd3b1?q=80&w=800&auto=format&fit=crop",
    { attributes: ["gps", "amoled"], expires_at: in2d, show_expiry: true, saves: 73, why: "Running · GPS watch" }),
  deal("kb-nuphy", "amazon", "NuPhy Air75 V2 Low-Profile Mechanical Keyboard", "electronics.keyboard", "109.00", "139.00",
    "https://images.unsplash.com/photo-1595044426077-d36d9236d54a?q=80&w=800&auto=format&fit=crop",
    { attributes: ["low-profile", "75-percent"], saves: 29, why: "Keyboards · Low-profile" }),
  deal("shoe-hoka", "rei", "HOKA Clifton 9 — Men's Road Running Shoes", "apparel.shoes", "112.00", "145.00",
    "https://images.unsplash.com/photo-1606107557195-0e29a4b5b4aa?q=80&w=800&auto=format&fit=crop",
    { attributes: ["running", "max-cushion"], saves: 26, why: "Running · Max cushion" }),
  deal("audio-bose", "amazon", "Bose QuietComfort Ultra Wireless Headphones", "electronics.audio", "299.00", "429.00",
    "https://images.unsplash.com/photo-1583394838336-acd977736f90?q=80&w=800&auto=format&fit=crop",
    { attributes: ["wireless", "noise-canceling"], saves: 88, why: "Audio · Bose" }),
  deal("mon-samsung-odyssey", "amazon", "Samsung 34\" Odyssey G5 Ultra-Wide Gaming Monitor", "electronics.monitor", "329.00", "549.00",
    "https://images.unsplash.com/photo-1593640408182-31c70c8268f5?q=80&w=800&auto=format&fit=crop",
    { attributes: ["ultrawide", "curved", "165hz"], saves: 44, why: "Monitors · Gaming" }),
  deal("home-instantpot", "amazon", "Instant Pot Duo 7-in-1 Electric Pressure Cooker, 6Qt", "home.kitchen", "79.00", "99.00",
    "https://images.unsplash.com/photo-1585515320310-259814833e62?q=80&w=800&auto=format&fit=crop",
    { attributes: ["pressure-cooker"], saves: 56, why: "Kitchen · Under $100" }),
  deal("travel-away", "rei", "Away The Bigger Carry-On — Hardside Spinner", "travel.luggage", "245.00", "295.00",
    "https://images.unsplash.com/photo-1565026057447-bc90a3dceb87?q=80&w=800&auto=format&fit=crop",
    { attributes: ["carry-on"], saves: 37, why: "Travel · Carry-on" }),
  deal("kb-logi", "bestbuy", "Logitech MX Mechanical Mini Wireless Keyboard", "electronics.keyboard", "129.00", "169.00",
    "https://images.unsplash.com/photo-1586920740099-1b0e10c2c10d?q=80&w=800&auto=format&fit=crop",
    { attributes: ["low-profile", "wireless"], saves: 48, hidden: false, why: "Keyboards · Office" }),
  deal("audio-echo", "amazon", "Echo Studio — High-Fidelity Smart Speaker", "electronics.audio", "154.00", "199.00",
    "https://images.unsplash.com/photo-1545454675-3531b543be5d?q=80&w=800&auto=format&fit=crop",
    { attributes: ["smart-speaker"], saves: 21, why: "Audio · Smart home" }),
];
