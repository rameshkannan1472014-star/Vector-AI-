// src/interfaces/vectorRepository.ts
// Interface defining the contract for Vector data persistence.

import { Vector } from '../models/vector';

export interface VectorRepository {
  create(vector: Vector): Promise<Vector>;
  findById(id: string): Promise<Vector | null>;
  update(id: string, updates: Partial<Vector>): Promise<Vector>;
  delete(id: string): Promise<void>;
  list(): Promise<Vector[]>;
}
