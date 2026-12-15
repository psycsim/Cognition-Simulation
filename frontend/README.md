# Psycsim Frontend

Next.js 14 (App Router, TypeScript, Tailwind, React Flow) app for building and
running simulated psychology studies. Deployed on Vercel. See the
[root README](../README.md) for how the whole system fits together.

## Layout

- `app/<page>/page.tsx`: the pages: `dashboard`, `samples`, `measures`,
  `simulation` (the step-graph builder), `account`, and the sign-in landing page
  at `app/page.tsx`. `analysis` exists but is currently redirected to the
  dashboard in `next.config.mjs`.
- `app/components/layout/`: the shared `AppLayout`, `Sidebar` and `SubHeader`.
  The sidebar's expanded/collapsed choice is kept in `localStorage`.
- `app/components/react-flow*`: the step-graph editor (step, measure and edge
  components).
- `app/utils/`: Supabase access (`db.ts`, which also routes guest sessions to an
  in-tab store), guest mode, credits/billing, the step-graph maths
  (`stepGraph.ts`) and sample distributions.
- `components/ui/`: shadcn/ui primitives.

## Environment variables

- `NEXT_PUBLIC_SUPABASE_URL`: Supabase project URL
- `NEXT_PUBLIC_SUPABASE_ANON_KEY`: Supabase anonymous API key
- `NEXT_PUBLIC_GOOGLE_CLIENT_ID`: Google One Tap client ID
- `NEXT_PUBLIC_DEV`: set to `development` to call the local backend at
  `http://127.0.0.1:5000`

## Development

```bash
npm install
npm run dev
```

Then open [http://localhost:3000](http://localhost:3000).

Type-check with `npx tsc --noEmit`.

## Deployment

Vercel deploys automatically on pushes to `main`.
