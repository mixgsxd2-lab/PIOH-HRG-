-- PIOH-HRG · 004 · Dados de referência (módulos, catálogo da lavanderia, checklist, equipe inicial)
insert into modules(slug, name, icon, color) values
 ('hotelaria','Hotelaria','bi-building','#1565C0'),
 ('higienizacao','Higienização','bi-droplet-half','#009245'),
 ('lavanderia','Lavanderia','bi-basket','#7E57C2'),
 ('manutencao','Manutenção','bi-tools','#F9A825'),
 ('transporte','Transporte','bi-truck','#00ACC1'),
 ('nutricao','Nutrição','bi-egg-fried','#EF6C00'),
 ('seguranca','Segurança Patrimonial','bi-shield-lock','#C62828')
on conflict (slug) do nothing;

insert into services(module_id, name, icon, color, required_fields, items, sizes)
select (select id from modules where slug = 'lavanderia'), v.name, 'bi-basket', '#7E57C2',
       '["items","photo_before","photo_after"]'::jsonb, v.items::jsonb, v.sizes::jsonb
from (values
 ('Forragem', '["Lençol","Fronha","Cobertor"]', '[]'),
 ('Forragem Especial', '["Lençol","Fronha","Cobertor","Forro impermeável"]', '[]'),
 ('VIP', '["Lençol","Fronha","Toalha de banho","Toalha de rosto","Roupão"]', '["P","M","G","GG","XG"]'),
 ('Abastecimento', '["Lençol","Fronha","Toalha de banho","Toalha de rosto","Cobertor"]', '[]'),
 ('Enxoval', '["Lençol","Fronha","Toalha de banho","Toalha de rosto","Cobertor","Bata"]', '["P","M","G","GG","XG","Infantil"]'),
 ('Travesseiro', '["Travesseiro"]', '[]'),
 ('Fronha', '["Fronha"]', '[]'),
 ('Toalha', '["Toalha de banho","Toalha de rosto"]', '[]'),
 ('Bata', '["Bata"]', '["P","M","G","GG","XG","Infantil"]'),
 ('Privativas', '["Calça privativa","Blusa privativa"]', '["P","M","G","GG","XG"]')
) as v(name, items, sizes)
on conflict (module_id, name) do nothing;

insert into checklist_items(category, label, sort) values
 ('mobiliario','Cama/maca limpa e íntegra',1),('mobiliario','Mesa de cabeceira e mesa de refeição limpas',2),
 ('mobiliario','Poltrona/cadeira de acompanhante íntegra',3),('mobiliario','Grades e comandos da cama funcionando',4),
 ('banheiro','Vaso sanitário higienizado',1),('banheiro','Pia e torneira limpas e funcionando',2),
 ('banheiro','Box/chuveiro limpos e sem vazamento',3),('banheiro','Dispensers de sabonete, papel e álcool abastecidos',4),
 ('banheiro','Barras de apoio e campainha íntegras',5),
 ('piso_paredes','Piso limpo, seco e sem danos',1),('piso_paredes','Paredes e rodapés limpos e íntegros',2),
 ('piso_paredes','Portas e maçanetas higienizadas',3),
 ('gases_medicinais','Régua de gases íntegra',1),('gases_medicinais','Saída de oxigênio funcionando',2),
 ('gases_medicinais','Saída de vácuo/ar comprimido funcionando',3),
 ('iluminacao','Iluminação geral funcionando',1),('iluminacao','Luz de cabeceira funcionando',2),
 ('iluminacao','Tomadas íntegras',3),
 ('climatizacao','Ar-condicionado funcionando',1),('climatizacao','Filtro/grelhas limpos',2),
 ('climatizacao','Controle remoto disponível',3)
on conflict (category, label) do nothing;

insert into users(matricula, full_name, role) values
 ('7221','Elton Victor da Costa','operador'),
 ('7364','Hudson Santos da Silva','operador'),
 ('7215','José Mário da Silva','operador'),
 ('7352','Jefferson Albuquerque','operador'),
 ('7311','José Alexandre Rodrigues','admin')
on conflict (matricula) do nothing;
