# AsaOZ™ — Design System (Shopify storefront, inspired by asa-oz.com)

Source of truth: the live asa-oz.com site (measured 2026-12-14).
The Shopify store is the *shop*, not a second website: it borrows this
system's colour, type, and voice, with a shop-first structure.

## Colour (measured on asa-oz.com)

| Token | Value | Role |
|---|---|---|
| `--bg` | `#FAF5EC` (rgb 250,245,236) | Page background, warm cream |
| `--ink` | `#2B2118` (rgb 43,33,24) | Headlines, primary text |
| `--body` | `#3A2F22` (rgb 58,47,34) | Body copy |
| `--accent` | warm tan / bronze (site nav + buttons) | Links, buttons, accents |
| `--dark` | deep brown (top bar) | Header bar, footer ground |

Shopify Helio mapping: Background `#FAF5EC`, Text `#2B2118`,
Button `#2B2118` with `#FAF5EC` text, Accent `#B07D4F`-family tan
(eyeball against site buttons before publishing).

## Typography (measured on asa-oz.com)

- Headings: **Jost** (geometric sans, sentence case, tight)
- Body: **Lato** (humanist sans, 60–75ch measure)
- Voice: "Explore. Experience. Connect." — periods, no exclamations.

Shopify Helio mapping: Heading font = Jost, Body font = Lato.

## Voice & copy rules

- Hook / bridge / detail per text block (3 levels, never 2).
- One verb per button ("Shop bags", "View best sellers").
- No em-dashes in new copy; sentence case.
- Trust line under hero actions: EU warehouses · 3–7 days · free shipping baked in.

## Storefront structure (target)

1. Announcement: "Free EU shipping on every travel essential"
2. Header: Logo · Shop (Bags & Luggage / Tech & Power / Toiletry & Packing) · Search · Account · Cart
3. Hero (Rich text): hook "Travel light. Journey well." + bridge + CTA "Shop best sellers"
4. Category tiles (Collection list: Grid) -> the 3 collections
5. Best sellers (Featured collection: power bank, duffel, luggage, cables, smartwatch)
6. Trust strip: EU warehouses / 3–7 day delivery / Free shipping included / Easy returns
7. Brand line (Pull quote): "Explore. Experience. Connect." + link to asa-oz.com
8. Email signup (footer area)
9. Footer: Shop links, Help (Shipping/Returns/Contact), "Part of Asa-OZ™" line

Removed: tee Rich text hero, tee Image-with-text, sold-out Featured product.
