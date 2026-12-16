/**
 * The machine-readable error contract (spec: "Errors are machine-readable"):
 * every error response carries `{"error": {"code", "message", "details"?}}`
 * with one code per status family, and never a stack trace or an internal
 * path. `errorBody` is a pure mapping so the shape is testable without HTTP.
 */

export type ErrorCode =
  | 'VALIDATION_ERROR'
  | 'UNAUTHENTICATED'
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'METHOD_NOT_ALLOWED'
  | 'CONFLICT'
  | 'INTERNAL_ERROR'

export interface FieldIssue {
  field: string
  message: string
}

export interface ErrorBody {
  error: {
    code: ErrorCode
    message: string
    details?: FieldIssue[]
  }
}

export class ApiError extends Error {
  readonly status: number
  readonly code: ErrorCode
  readonly details?: FieldIssue[]

  constructor(
    status: number,
    code: ErrorCode,
    message: string,
    details?: FieldIssue[],
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }

  static validation(details: FieldIssue[]): ApiError {
    return new ApiError(
      400,
      'VALIDATION_ERROR',
      'invalid request payload',
      details,
    )
  }

  static unauthenticated(message = 'authentication required'): ApiError {
    return new ApiError(401, 'UNAUTHENTICATED', message)
  }

  static forbidden(message: string): ApiError {
    return new ApiError(403, 'FORBIDDEN', message)
  }

  static notFound(message = 'resource not found'): ApiError {
    return new ApiError(404, 'NOT_FOUND', message)
  }

  static methodNotAllowed(): ApiError {
    return new ApiError(405, 'METHOD_NOT_ALLOWED', 'method not allowed')
  }

  static conflict(message: string): ApiError {
    return new ApiError(409, 'CONFLICT', message)
  }
}

/** Pure mapping of an ApiError onto the pinned response body. */
export function errorBody(error: ApiError): ErrorBody {
  const body: ErrorBody = {
    error: {
      code: error.code,
      message: error.message,
    },
  }
  if (error.details !== undefined) {
    body.error.details = error.details
  }
  return body
}
