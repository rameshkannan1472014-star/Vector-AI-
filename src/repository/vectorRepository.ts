// src/repository/vectorRepository.ts
// Concrete implementation of the VectorRepository interface used by Vector AI.

import { Vector } from '../models/vector';
import { VectorRepository } from '../interfaces/vectorRepository';

/**
 * In‑memory repository for Vector entities.
 * This implementation satisfies the contract required by the application
 * and is used in both production (via DI) and unit tests.
 */
export class InMemoryVectorRepository implements VectorRepository {
  private store: Map<string, Vector> = new Map();

  async create(vector: Vector): Promise<Vector> {
    if (!vector.id) {
      throw new Error('Vector must have an id');
    }
    if (this.store.has(vector.id)) {
      throw new Error(`Vector with id ${vector.id} already exists`);
    }
    this.store.set(vector.id, vector);
    return vector;
  }

  async findById(id: string): Promise<Vector | null> {
    return this.store.get(id) ?? null;
  }

  async update(id: string, updates: Partial<Vector>): Promise<Vector> {
    const existing = this.store.get(id);
    if (!existing) {
      throw new Error(`Vector with id ${id} not found`);
    }
    const updated = { ...existing, ...updates } as Vector;
    this.store.set(id, updated);
    return updated;
  }

  async delete(id: string): Promise<void> {
    if (!this.store.delete(id)) {
      throw new Error(`Vector with id ${id} not found`);
    }
  }

  async list(): Promise<Vector[]> {
    return Array.from(this.store.values());
  }
}
