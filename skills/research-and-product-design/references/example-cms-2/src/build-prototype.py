import json
css=open('page.css').read(); js=open('app.js').read().replace('__DATA__',open('data.json').read())
html=f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Trial to buyer · Growth Hub</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600;700&display=swap">
<style>{css}</style></head><body>
<div class="page"><aside class="guide-rail" id="guide" aria-label="Use cases"></aside><div class="app" id="app"></div></div>
<script>{js}</script></body></html>'''
open('cms-2-prototype.html','w').write(html); print(len(html))
