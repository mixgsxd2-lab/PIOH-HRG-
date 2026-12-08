-- PIOH-HRG · 008 · Perfis e módulos da equipe inicial + serviços básicos.
-- Só preenche o que ainda está vazio: não sobrescreve ajustes feitos depois pela tela de Administração.

-- Perfil e dados funcionais (apenas se o colaborador ainda está como operador sem módulos)
update users u set role = v.role, bond = v.bond, sector = v.sector, job_title = v.job_title
from (values
  ('7364', 'central',  'clt',          'Central Operacional', 'Operador de central'),
  ('7221', 'operador', 'clt',          'Hotelaria',           'Auxiliar de higienização'),
  ('7215', 'operador', 'terceirizado', 'Manutenção',          'Técnico de manutenção'),
  ('7352', 'operador', 'cooperado',    'Lavanderia',          'Auxiliar de lavanderia')
) as v(matricula, role, bond, sector, job_title)
where u.matricula = v.matricula and u.role = 'operador'
  and not exists (select 1 from user_modules m where m.user_id = u.id);

-- Módulos de cada colaborador
insert into user_modules(user_id, module_id)
select u.id, m.id
from (values
  ('7364', array['hotelaria','higienizacao','lavanderia','manutencao','transporte','nutricao','seguranca']),
  ('7221', array['higienizacao','hotelaria','lavanderia']),
  ('7215', array['manutencao']),
  ('7352', array['lavanderia','transporte'])
) as v(matricula, slugs)
join users u on u.matricula = v.matricula
join modules m on m.slug = any(v.slugs)
where not exists (select 1 from user_modules x where x.user_id = u.id)
on conflict do nothing;

-- Serviços básicos (os de Lavanderia já vêm do 004)
insert into services(module_id, name, default_priority, color, icon, required_fields)
select m.id, v.name, v.prio, v.color, v.icon, v.req::jsonb
from (values
  ('higienizacao', 'Higienização terminal',    'urgente', '#009245', 'bi-droplet-half', '[]'),
  ('higienizacao', 'Higienização concorrente', 'normal',  '#26A69A', 'bi-droplet',      '[]'),
  ('manutencao',   'Reparo hidráulico',        'urgente', '#F9A825', 'bi-wrench',       '["photo_after"]'),
  ('transporte',   'Transporte de materiais',  'normal',  '#00ACC1', 'bi-truck',        '[]')
) as v(slug, name, prio, color, icon, req)
join modules m on m.slug = v.slug
on conflict (module_id, name) do nothing;
