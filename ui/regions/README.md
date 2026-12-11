# Operating areas

`operating_areas.geojson` holds the real administrative boundaries of five
named areas. The app uses ONE world map; these are only an optional map
overlay and a label ("in Rubavu") — a position outside them is still plotted.

| Area | Country | Source | Licence |
|---|---|---|---|
| Rubavu, Rusizi, Nyagatare, Bugesera (districts) | Rwanda | Open Data Rwanda, via geoBoundaries `RWA ADM2` (2012) | CC BY 4.0 |
| Uvira (territory) | DR Congo | OCHA DR Congo, via geoBoundaries `COD ADM2` (2019) | CC BY 3.0 IGO |

Downloaded from https://www.geoboundaries.org (simplified geometry), coordinates
rounded to 5 decimals (~1 m).

To add an area, append a GeoJSON `Feature` (Polygon or MultiPolygon) with
properties `id` (lowercase), `name`, `country`, `source`.
