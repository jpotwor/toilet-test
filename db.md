Project vocabulary_app {
  database_type: 'sqlite'
}

Enum question_type {
  single_choice
  multiple_choice
}

Table users {
  id uuid [pk]
  email text [not null, unique]
  password_hash text [not null]
}

Table queries {
  id uuid [pk]
  user_id uuid [not null, ref: > users.id]
  term_id uuid [ref: > terms.id]
  text text [not null]
  quick_reply text
  created_at timestamptz [not null, default: `now()`]

  indexes {
    (user_id, created_at)
    term_id
  }
}

Table terms {
  id uuid [pk]
  text text [not null]
  type text [not null]
  definition text [not null]
  created_at timestamptz [not null, default: `now()`]

  Note: 'Text search is handled by an external search index.
  The term ID serves as the search document identifier.
  Multiple terms may have identical text but different meanings.'
}

Table questions {
  id uuid [pk]
  term_id uuid [not null, ref: > terms.id]
  type question_type [not null]
  question_text text [not null]
  options "text[]" [not null]
  solution "integer[]" [not null]
  explanations "text[]" [not null]

  indexes {
    term_id
  }

  Note: 'Exactly four options.
  Exactly four explanations, one per option.
  Solution is always an array of unique zero-based indices.
  Valid indices: 0, 1, 2, 3.
  Single-choice solution contains exactly one index.
  Multiple-choice solution contains zero to four indices.
  Solution order is irrelevant.'
}

Table question_answers {
  id uuid [pk]
  question_id uuid [not null, ref: > questions.id]
  user_id uuid [not null, ref: > users.id]
  reply "integer[]" [not null]
  correct boolean [not null]
  created_at timestamptz [not null, default: `now()`]

  indexes {
    (user_id, created_at)
    question_id
  }

  Note: 'Each row represents an individual attempt.
  Users may answer the same question multiple times.
  Reply follows the same index convention as solution, including an empty reply for multiple-choice questions.
  Correctness is evaluated by set equality.'
}
