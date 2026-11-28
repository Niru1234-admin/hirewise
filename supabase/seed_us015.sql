insert into hirewise.vacancies (id, title, description, status, closes_at)
values
    (
        '10000000-0000-4000-8000-000000000001',
        'AI Engineer',
        'Build and evaluate machine learning tools with the engineering team.',
        'published',
        now() + interval '14 days'
    ),
    (
        '10000000-0000-4000-8000-000000000002',
        'Product Designer',
        'Design accessible experiences for candidates and recruiters.',
        'draft',
        now() + interval '14 days'
    ),
    (
        '10000000-0000-4000-8000-000000000003',
        'Data Analyst',
        'Develop reporting tools and explain trends in recruitment data.',
        'published',
        now() - interval '1 day'
    ),
    (
        '10000000-0000-4000-8000-000000000004',
        'Backend Engineer',
        'Build reliable APIs for internal applications.',
        'closed',
        now() + interval '14 days'
    )
on conflict (id) do update
set title = excluded.title,
    description = excluded.description,
    status = excluded.status,
    closes_at = excluded.closes_at;