// tests/repository.test.ts
import { InMemoryVectorRepository, VectorRecord } from "../src/repository";

describe("InMemoryVectorRepository", () => {
  let repo: InMemoryVectorRepository;

  beforeEach(() => {
    repo = new InMemoryVectorRepository();
  });

  test("create and read record", async () => {
    const record: VectorRecord = { id: "1", vector: [0.1, 0.2, 0.3] };
    await repo.create(record);
    const fetched = await repo.read("1");
    expect(fetched).toEqual(record);
  });

  test("update existing record", async () => {
    const record: VectorRecord = { id: "2", vector: [1, 2, 3] };
    await repo.create(record);
    await repo.update("2", { vector: [4, 5, 6] });
    const updated = await repo.read("2");
    expect(updated?.vector).toEqual([4, 5, 6]);
  });

  test("delete record", async () => {
    const record: VectorRecord = { id: "3", vector: [7, 8, 9] };
    await repo.create(record);
    await repo.delete("3");
    const afterDelete = await repo.read("3");
    expect(afterDelete).toBeNull();
  });

  test("list records", async () => {
    const rec1: VectorRecord = { id: "a", vector: [0] };
    const rec2: VectorRecord = { id: "b", vector: [1] };
    await repo.create(rec1);
    await repo.create(rec2);
    const list = await repo.list();
    expect(list).toHaveLength(2);
    expect(list).toEqual(expect.arrayContaining([rec1, rec2]));
  });
});
