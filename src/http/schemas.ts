import { z } from 'zod'

/**
 * The request payload contracts (spec delta). The password bounds are bytes,
 * not characters: bcrypt silently truncates beyond 72 bytes, so the cap is
 * honest under both supported hash families (design D2).
 */
const EMAIL = z.email()

const PASSWORD_BYTES = z.string().refine((value) => {
  const bytes = Buffer.byteLength(value, 'utf8')
  return bytes >= 8 && bytes <= 72
}, 'must be 8 to 72 bytes')

export const registerSchema = z.object({
  email: EMAIL,
  password: PASSWORD_BYTES,
})

/** Login validates shape only: verification decides the credential. */
export const loginSchema = z.object({
  email: EMAIL,
  password: z.string(),
})

/** Note content: non-empty, at most 10 000 characters (spec delta). */
export const noteSchema = z.object({
  content: z.string().min(1).max(10_000),
})

export type RegisterInput = z.infer<typeof registerSchema>
export type LoginInput = z.infer<typeof loginSchema>
export type NoteInput = z.infer<typeof noteSchema>
