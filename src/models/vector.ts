// src/models/vector.ts
// Simple data model for a Vector used throughout the application.

export interface Vector {
  id: string;
  values: number[];
  metadata?: Record<string, any>;
}
