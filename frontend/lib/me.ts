import { z } from "zod";

// Do not probe eval/new Function under the production nonce CSP.
z.config({ jitless: true });

export const MeResponseSchema = z.strictObject({
  user: z.strictObject({
    id: z.uuid(),
    email: z.string().max(320).nullable(),
    display_name: z.string().max(255).nullable(),
  }),
  ledgers: z
    .array(
      z.strictObject({
        id: z.uuid(),
        name: z.string().min(1).max(120),
        role: z.enum(["owner", "editor", "viewer"]),
        base_currency: z.string().regex(/^[A-Z]{3}$/),
        timezone: z.string().min(1).max(64),
      }),
    )
    .min(1)
    .refine(
      (ledgers) => new Set(ledgers.map(({ id }) => id.toLowerCase())).size === ledgers.length,
    ),
});
export type MeResponse = z.infer<typeof MeResponseSchema>;
