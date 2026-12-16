import type { z } from 'zod'
import { ApiError, type FieldIssue } from './errors.js'

/**
 * Validates a request body against a schema, refusing it with the pinned
 * VALIDATION_ERROR body and field-level details. The refusal never echoes the
 * offending value: Zod issue messages describe the expectation, not the input.
 */
export function parseBody<T>(schema: z.ZodType<T>, body: unknown): T {
  const result = schema.safeParse(body)
  if (!result.success) {
    const details: FieldIssue[] = result.error.issues.map((issue) => ({
      field: issue.path.map(String).join('.') || 'body',
      message: issue.message,
    }))
    throw ApiError.validation(details)
  }
  return result.data
}
