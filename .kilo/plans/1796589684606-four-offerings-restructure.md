# Restructure Asa-OZ™ around four offerings (Collective, Experiences, Essentials, Discover)

## Goal

Restructure the site from a generic membership club + store into four interconnected offerings, per the business feedback: AsaOZ™ Collective (membership community), AsaOZ™ Experiences (cultural hosting/adventures), AsaOZ™ Essentials (e-commerce/merch), AsaOZ™ Discover (e-books/digital products/workshops). Full restructure in one pass: navigation, homepage, new offering pages, store reframed as Essentials, product tagging, membership tracking.

## Decisions (confirmed)

- Scope: full restructure (nav + homepage + 3 new offering pages + store reframe + product tags + membership fields).
- Payments: manual/external (no payment integration). Membership is a single paid tier tracked as an account flag (`membership_status`: active/expired/cancelled/none). Payment collected off-site (bank transfer, etc.).
- Offering pages: CMS-editable (added to `cms.PAGES`), with dedicated templates like about.html but simpler.
- Navigation: dropdown "Offerings" containing Collective, Experiences, Essentials (->/store), Discover; plus About, FAQ, Contact, Sign in. Desktop: CSS hover dropdown. Mobile: flat list in mobile_menu.html (no accordion, simpler).
- Product tags: add `offering` column to products (collective/experiences/essentials/discover). Store filters by offering AND type (both dimensions). Offering pages show related products filtered by offering.
- Experiences: enquiry-based listings (not bookable events). People register interest via the existing booking form. No capacity tracking.
- Store URL: keep `/store` (nav label changes to "Essentials").
- About page: reorganized to introduce the 4 divisions.
- Homepage: keep existing hero/signup/marquee/how-it-works; add 4-offering grid as a new section (between hero and marquee, or after how-it-works). Content from cms home "offerings" section.

## Current state

- CMS pages: home, about, faq, terms, privacy, policies, contact, sitewide, store, booking, blog, emails. Nav items stored in `navigation` table, fallback to hardcoded list in header.html.
- Products table: id, name, type, price, img, desc, active, sort. No offering field.
- Users table: no membership fields.
- Store template filters by product type only.
- Homepage has hero signup, marquee, how-it-works, etc.

## Changes needed

### 1. Database (db.py)

- Add `offering TEXT NOT NULL DEFAULT 'essentials'` column to `products` table (migration via `_ensure_column`).
- Add `membership_status TEXT NOT NULL DEFAULT ''` column to `users` table (migration). Single paid tier: values are '', 'active', 'expired', 'cancelled'.
- Update `list_products` signature: `list_products(active_only=False, offering=None)`. Add offering to WHERE clause if provided.
- `save_product` already uses dict binding with `:key` placeholders; adding `offering` to the product dict flows through. No code change needed beyond the column.
- Store filtering happens in the template (store_grid.html Jinja `{% if %}`), not the route. The route passes `offering_filter` and `type_filter` to the template. Both filters are ANDed in the template condition.
- `cms.PAGES` keys automatically appear in the admin pages list (`/admin/pages`), so new CMS pages need no admin changes.

### 2. CMS schema (cms.py)

Add three new pages to `PAGES`: `collective`, `experiences`, `discover`. Each needs:
- hero section: eyebrow (text), title (text), lede (richtext)
- what section: heading (text), body (richtext), pillars (list of {name, body})
- features section: list of {title, body} (or use lines type)
- cta section: heading (text), body (richtext), button_label (text), button_url (text)

Model after the `about` page schema but simpler (no film/video section). Also add an "offerings" section to the `home` page schema: a list of 4 items (name, tagline, url, image) for the homepage entry-point grid.

Update the `store` page CMS defaults: hero_title -> "AsaOZ™ Essentials", hero_lede -> merchandise/travel accessories copy.

Update the `about` page CMS: add a new "divisions" section listing the 4 offerings with name, tagline, url. Keep existing sections.

### 3. Routes (app.py)

- Add routes: `/collective`, `/experiences`, `/discover` (each renders its template with cms content + related products).
- Add to `ENDPOINT_PAGE` mapping: `"collective": "collective"`, `"experiences": "experiences"`, `"discover": "discover"`.
- Update `inject_globals` context processor (not `_inject_cms_helpers`): add `cms_collective`, `cms_experiences`, `cms_discover` to the flattened CMS globals. Also add `cms_home` if needed for the offerings grid.
- Update `store` route: accept `offering` query param; filter products by offering if provided (AND with type filter).
- Update store grid partial endpoint: accept `offering` param too.

### 4. Templates

- Create `collective.html`, `experiences.html`, `discover.html` (simpler than about.html: hero + what + features + CTA + related products grid). Reuse about.css or get minimal inline styles.
- Update `header.html`: replace hardcoded nav fallback with dropdown. Desktop: CSS hover dropdown for "Offerings". The dropdown contains 4 links. Mobile: handled by mobile_menu.html.
- Update `mobile_menu.html`: add offerings as a flat list (Collective, Experiences, Essentials, Discover) instead of accordion.
- Update `index.html`: add 4-offering entry-point grid section (cards linking to each offering page). Content from cms home "offerings" section. Place after the hero/signup section.
- Update `store.html`: reframe hero as "Essentials". Add offering filter buttons (All, Collective, Experiences, Essentials, Discover) alongside existing type filters. Both filters work together (AND).
- Update `product.html`: show offering badge (small pill with offering name).
- Update `about.html`: add a "divisions" section rendering the 4 offerings as cards.

### 5. Membership

- Add `membership_status` to admin user edit form (`/admin/users/<id>`). Admin can set: '', 'active', 'expired', 'cancelled'.
- Member area (`/account`) shows membership status badge.
- Collective page links to signup with a flash message: "Join the Collective to access member benefits."
- API: `membership_status` flows through user PATCH (already passes data dict).

### 6. Admin

- Product form: add `offering` select field (collective, experiences, essentials, discover). Default: essentials.
- User edit form: add `membership_status` select field.

### 7. CSS

- Dropdown nav: desktop hover (CSS `:hover` on `.nav-offerings` container), mobile handled by mobile menu.
- Offering cards on homepage: reuse existing `.feature-card` or `.card` styles.
- New offering pages: reuse about.css classes (`.page-section`, `.page-block`, etc.).
- Offering badge on product: small pill style.

### 8. Tests

- Smoke tests for new routes: /collective, /experiences, /discover return 200.
- Store filter by offering returns correct subset.
- Store filter by offering + type (AND) works.
- Nav renders dropdown with 4 offerings.

### 9. API / MCP coverage

- Product API (`POST/PATCH /api/v1/products`): `offering` field flows through (dict-based). No endpoint change needed.
- User API (`PATCH /api/v1/users/<id>`): `membership_status` flows through (dict-based). No endpoint change needed.
- CMS pages API (`PATCH /api/v1/pages/<page>`): new pages (collective, experiences, discover) automatically available. No endpoint change needed.
- Add `offering` filter to `GET /api/v1/products`: `?offering=essentials`.
- New routes (`/collective`, `/experiences`, `/discover`) are public pages, not API endpoints. No API change needed.

## Ordered tasks

0. **Create branch**: `git checkout -b feat/four-offerings-restructure` from master. All changes go on this branch. Push and open a PR when done.
1. **DB migrations**: add `offering` to products, `membership_status` to users. Update `list_products` to filter by offering.
2. **CMS schema**: add `collective`, `experiences`, `discover` pages + `offerings` section on home + `divisions` section on about. Update store/about CMS defaults.
3. **Routes**: add 3 new routes. Update `ENDPOINT_PAGE`. Update `_inject_cms_helpers`. Update store route with offering filter.
4. **Templates**: create 3 offering templates. Update header.html (dropdown). Update mobile_menu.html. Update index.html (4-offering grid). Update store.html (reframe + offering filter). Update product.html (badge). Update about.html (divisions section).
5. **Admin**: add offering field to product form. Add membership_status to user edit form.
6. **Membership**: display in account overview. Link from Collective page.
7. **CSS**: dropdown + offering cards.
8. **Tests**: smoke tests for new routes and filters.
9. **PR**: push branch, open PR against master, run full test suite in CI.

## Risks

- Nav dropdown on mobile: handled by keeping mobile menu flat (no dropdown). Desktop dropdown uses CSS hover.
- CMS pages need templates; without them, new routes 404. Must create templates alongside schema.
- Product `offering` default 'essentials' means existing products show under Essentials automatically.
- The `ENDPOINT_PAGE` mapping drives `_current_cms()`; new pages need entries or cms will be empty.
- Membership status is manual (no payment), so admin must update it. Document this.
- About page reorganization must preserve existing sections (add new, don't replace).
- Offering page templates should be simpler than about.html to avoid scope creep.
- Store filter interaction: offering AND type filters. If a product has offering=essentials and type=apparel, filtering by offering=essentials AND type=apparel shows it. Filtering by offering=collective shows nothing (no products tagged collective yet).

## Out of scope

- Payment processing (manual/external per decision).
- Experience booking/registration system (enquiry-based per decision).
- Membership billing/subscription management UI.
- Shopify integration changes.
- Multi-tier membership (single paid tier per decision).
- Scheduled tasks or automation.
PLANEOF
echo "plan updated"