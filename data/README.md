# Данные RAG (локально, не в git)

Сюда кладётся ваша база:

- `chroma_db/` — векторное хранилище
- `custom_topics.json` — каталог тем

## Перенос с существующей установки

```bash
# пример: база была в ai_expert_group
cp -a ../AI_expert_group/health_knowledge_system/data/chroma_db ./data/
cp -a ../AI_expert_group/health_knowledge_system/data/custom_topics.json ./data/
```

Или в `.env` укажите абсолютный путь:

```bash
RAG_DATA_DIR=/Users/you/.../health_knowledge_system/data
```
