#!/usr/bin/env python3
"""Writes layouts/chibi.json: the five scene options repeat the same patches, so they are generated."""
import json
SC=[("dawn","Dawn"),("day","Day"),("sunset","Sunset"),("night","Night"),("late","Late Night")]
A="mods/chibi-sidebar/art"
img=lambda n:{"image":f"{A}/{n}.png","fit":"cover"}
blur=lambda k:{"image":f"{A}/blur-{k}.png","fit":"cover"}
pane={"gap":8,"radius":8,"background":blur("night"),"border":{"width":1,"color":"#ffffff42"},
 "focus":{"width":1,"color":"#5fe3da"},"focus_lone":True,"veil":0.15,"lone":True,
 "header":{"content":{"mod":"chibi-head"},"program_background":False,"height":36}}
opt_set={k:{"root":{"background":img(f"scene-{k}")},
            "chibi-main":{"background":img(f"empty-{k}"),"content":{"pane":{"background":blur(k)}}},
            "chibi-tabs":{"background":{"image":f"{A}/tab-{k}.png","fit":"cover"}}} for k,_ in SC}
d={
 "id":"root","type":"row","title":"Chibi","titlebar":"none","resizable":False,
 "options":{
  "scene":{"kind":"choice","label":"Scene","description":"The lake behind the window. Used when Follow clock is off.","default":"night",
           "choices":[{"value":k,"label":n} for k,n in SC],"set":opt_set},
  "follow_clock":{"kind":"switch","label":"Follow Clock","description":"Dawn 5-9, Day 9-17, Sunset 17-20, Night 20-1, Late Night 1-5.","default":True},
  "motion":{"kind":"switch","label":"Motion","description":"Characters bob and breathe while this window has focus.","default":True}},
 "theme":"graphite",
 "colors":{"background":"#0d0e1e","foreground":"#f3f4fb","canvas":"#12142a","chrome":"#12142a","accent":"#5fe3da","border":"#ffffff42","muted":"#c3c7da"},
 "terminal_opacity":0.52,"terminal_padding":[8,16],
 "ui_font":"Rounded Mplus 1c",
 "background":img("scene-night"),"padding":8,"gap":8,
 "children":[
  # The sidebar block sits in a column with a block that draws nothing: the always-running rest timer (mod chibi-rest)
  # needs a place in the layout to run. The column has no gap, so nothing moves.
  {"id":"chibi-side","type":"column","size":{"px":240},"gap":0,"resizable":False,"children":[
    {"id":"chibi-sidebar","type":"block","content":{"mod":"chibi-sidebar"}},
    {"id":"chibi-rest-host","type":"block","size":{"px":0},"content":{"mod":"chibi-rest"}}]},
  {"id":"work","type":"column","gap":8,"resizable":False,"children":[
    {"id":"chibi-tabs","type":"block","size":{"px":38},"window_drag":True,"radius":8,
     "border":{"width":1,"color":"#ffffff42"},"background":{"image":f"{A}/tab-night.png","fit":"cover"},"content":{"mod":"chibi-tabs"}},
    {"id":"chibi-body","type":"row","gap":0,"resizable":False,"children":[
      {"id":"chibi-main","type":"block","radius":8,"background":img("empty-night"),"content":{"tab":"active","pane":pane}},
      {"id":"chibi-probe","type":"block","size":{"px":0},"content":{"mod":"chibi-tabs","props":{"probe":True}}}]}]}]}
out = __import__("pathlib").Path(__file__).resolve().parent.parent / "layouts" / "chibi.json"
out.write_text(json.dumps(d, indent=2) + "\n")
