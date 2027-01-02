// tests/vectorRepository.test.ts
// Unit tests for the InMemoryVectorRepository implementation.

import { InMemoryVectorRepository } from '../src/repository/vectorRepository';
import { Vector } from '../src/models/vector';

describe('InMemoryVectorRepository', () => {
  let repo: InMemoryVectorRepository;
  const sample: Vector = { id: 'v1', values: [1, 2, 3] };

  beforeEach(() => {
    repo = new InMemoryVectorRepository();
  });

  test('create stores a vector', async () => {
    const created = await repo.create(sample);
    expect(created).toEqual(sample);
    const fetched = await repo.findById(sample.id);
    expect(fetched).toEqual(sample);
  });

  test('create throws on duplicate id', async () => {
    await repo.create(sample);
    await expect(repo.create(sample)).rejects.toThrow(/already exists/);
  });

  test('update modifies existing vector', async () => {
    await repo.create(sample);
    const updates = { values: [4, 5, 6] };
    const updated = await repo.update(sample.id, updates);
    expect(updated.values).toEqual([4, 5, 6]);
  });

  test('delete removes a vector', async () => {
    await repo.create(sample);
    await repo.delete(sample.id);
    const fetched = await repo.findById(sample.id);
    expect(fetched).toBeNull();
  });

  test('list returns all vectors', async () => {
    const v2: Vector = { id: 'v2', values: [7, 8, 9] };
    await repo.create(sample);
    await repo.create(v2);
    const list = await repo.list();
    expect(list).toHaveLength(2);
    expect(list).toEqual(expect.arrayContaining([sample, v2]));
  });
});
