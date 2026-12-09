"""Генерирует демо-файлы товаров: архив пресетов и финмодель кофейни (xlsx)."""
import io, random, zipfile
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
OUT = Path(__file__).resolve().parent.parent / "backend/app/seed_files"
random.seed(7)
names = ["Иней", "Полярная ночь", "Северное сияние", "Белые ночи", "Туман над рекой", "Онега", "Вологодское кружево",
         "Сосны", "Снежный наст", "Морошка", "Ладога", "Карельский гранит", "Тундра", "Серебро", "Метель", "Рассвет",
         "Лёд", "Кижи", "Беломорье", "Хвоя"]
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("README.txt", "Пресеты «Северный свет» — 40 шт. (20 цветных + 20 ч/б)\n\nLightroom Classic: Файл → Импорт профилей и пресетов → выберите папку.\n"
               "Lightroom mobile: откройте .xmp через «Импорт пресетов».\n\nДемо-товар магазина «Ключница» (KeyVault). Пресеты сгенерированы для демонстрации.\n")
    n = 0
    for bw in (False, True):
        for name in names:
            n += 1
            temp, tint, exp = random.randint(-900, 600), random.randint(-15, 15), round(random.uniform(-0.6, 0.5), 2)
            z.writestr(f"Северный свет/{n:02d} {name}{' ч-б' if bw else ''}.xmp", f'''<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
   crs:PresetType="Normal" crs:Name="NL {n:02d} {name}" crs:Temperature="{temp:+d}" crs:Tint="{tint:+d}"
   crs:Exposure2012="{exp:+.2f}" crs:Contrast2012="{random.randint(-20, 25):+d}" crs:Highlights2012="{random.randint(-60, -10)}"
   crs:Shadows2012="{random.randint(10, 50):+d}" crs:Clarity2012="{random.randint(-10, 20):+d}"
   crs:Vibrance="{random.randint(-20, 25):+d}" crs:ConvertToGrayscale="{str(bw)}"/>
 </rdf:RDF>
</x:xmpmeta>
''')
(OUT / "presets_northern_light.zip").write_bytes(buf.getvalue())

wb = Workbook(); ws = wb.active; ws.title = "Модель"
hdr = Font(bold=True, color="FFFFFF"); fill = PatternFill("solid", fgColor="1D4ED8")
ws["A1"] = "Финансовая модель кофейни на 12 месяцев"; ws["A1"].font = Font(bold=True, size=14)
ws["A2"] = "Голубые ячейки — допущения, меняйте их. Остальное считается формулами."
inputs = [("Чеков в день (старт)", 90), ("Рост чеков в месяц, %", 6), ("Средний чек, ₽", 340), ("Себестоимость, % от выручки", 31),
          ("Аренда в месяц, ₽", 85000), ("ФОТ в месяц, ₽", 260000), ("Прочие расходы, ₽", 45000), ("Налог УСН, % от выручки", 6),
          ("Вложения на запуск, ₽", 1900000), ("Рабочих дней в месяце", 30)]
blue = PatternFill("solid", fgColor="DBEAFE")
for i, (k, v) in enumerate(inputs, start=4):
    ws.cell(i, 1, k); c = ws.cell(i, 2, v); c.fill = blue
r0 = 16
cols = ["Месяц", "Чеков в день", "Выручка", "Себестоимость", "Аренда", "ФОТ", "Прочее", "Налог", "Прибыль", "Накопленно"]
for j, h in enumerate(cols, start=1):
    c = ws.cell(r0, j, h); c.font = hdr; c.fill = fill; c.alignment = Alignment(horizontal="center")
for m in range(1, 13):
    r = r0 + m
    ws.cell(r, 1, m)
    ws.cell(r, 2, f"=ROUND($B$4*(1+$B$5/100)^({m}-1),0)")
    ws.cell(r, 3, f"=B{r}*$B$6*$B$13")
    ws.cell(r, 4, f"=C{r}*$B$7/100")
    ws.cell(r, 5, "=$B$8"); ws.cell(r, 6, "=$B$9"); ws.cell(r, 7, "=$B$10")
    ws.cell(r, 8, f"=C{r}*$B$11/100")
    ws.cell(r, 9, f"=C{r}-D{r}-E{r}-F{r}-G{r}-H{r}")
    ws.cell(r, 10, f"=-$B$12+SUM($I${r0+1}:I{r})")
    for j in range(3, 11):
        ws.cell(r, j).number_format = '# ##0 ₽'
ws.cell(r0 + 14, 1, "Окупаемость, мес."); ws.cell(r0 + 14, 2, f'=IFERROR(MATCH(TRUE,INDEX(J{r0+1}:J{r0+12}>=0,0),0),"> 12")')
ws.column_dimensions["A"].width = 32
for col in "BCDEFGHIJ":
    ws.column_dimensions[col].width = 15
wb.properties.creator = "Ключница (демо KeyVault)"
wb.save(OUT / "finmodel_coffee.xlsx")
for f in OUT.iterdir(): print(f.name, f.stat().st_size)
