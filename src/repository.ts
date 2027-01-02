// src/repository.ts
// Concrete implementation of the Vector AI data repository.

export interface VectorRecord {
  id: string;
  vector: number[];
  metadata?: Record<string, any>;
}

export interface VectorRepository {
  create(record: VectorRecord): Promise<void>;
  read(id: string): Promise<VectorRecord | null>;
  update(id: string, updates: Partial<VectorRecord>): Promise<void>;
  delete(id: string): Promise<void>;
  list(): Promise<VectorRecord[]>;
}

// Simple in-memory repository used for development and testing.
export class InMemoryVectorRepository implements VectorRepository {
  private store: Map<string, VectorRecord> = new Map();

  async create(record: VectorRecord): Promise<void> {
    if (this.store.has(record.id)) {
      throw new Error(`Record with id ${record.id} already exists`);
    }
    this.store.set(record.id, { ...record });
  }

  async read(id: string): Promise<VectorRecord | null> {
    const record = this.store.get(id);
    return record ? { ...record } : null;
  }

  async update(id: string, updates: Partial<VectorRecord>): Promise<void> {
    const existing = this.store.get(id);
    if (!existing) {
      throw new Error(`Record with id ${id} not found`);
    }
    const updated = { ...existing, ...updates };
    this.store.set(id, updated);
  }

  async delete(id: string): Promise<void> {
    if (!this.store.delete(id)) {
      throw new Error(`Record with id ${id} not found`);
    }
  }

  async list(): Promise<VectorRecord[]> {
    return Array.from(this.store.values()).map(r => ({ ...r }));
  }
}
