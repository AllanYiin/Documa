// Recognition forms, not conversion factors. Short or context-dependent
// spellings are offered separately from the preselected entries.
export const measurementUnitCatalog = {
  weight: {
    recommended: [
      "公克", "克", "gram", "grams", "毫克", "毫公克", "mg", "milligram", "milligrams",
      "微克", "微公克", "µg", "μg", "mcg", "microgram", "micrograms",
      "奈克", "納克", "纳克", "ng", "nanogram", "nanograms", "皮克", "pg", "picogram", "picograms",
      "fg", "femtogram", "femtograms", "公斤", "千克", "kg", "kilogram", "kilograms",
      "公擔", "公担", "quintal", "quintals", "公噸", "公吨", "噸", "吨", "tonne", "tonnes",
      "台斤", "臺斤", "日斤", "市斤", "斤", "港斤", "司馬斤", "司马斤", "庫平斤", "库平斤", "營造庫平斤",
      "台兩", "臺兩", "市兩", "市两", "司馬兩", "司马两", "庫平兩", "库平两",
      "磅", "英磅", "lb", "lbs", "lb.", "lbs.", "pound", "pounds",
      "盎司", "溫司", "常衡盎司", "金衡盎司", "特洛伊盎司", "troy oz", "oz t", "troy ounce", "troy ounces",
      "克拉", "carat", "carats", "格令", "grain", "grains", "英石",
      "長噸", "长吨", "短噸", "短吨", "英噸", "美噸", "long ton", "long tons", "short ton", "short tons",
      "英擔", "美擔", "hundredweight", "pennyweight", "dwt",
      "道爾頓", "道尔顿", "dalton", "daltons", "原子質量單位", "原子质量单位"
    ],
    optional: [
      "g", "t", "q", "ug", "oz", "oz.", "ounce", "ounces", "ct", "ct.", "kt", "gr", "st", "cwt",
      "u", "Da", "dram", "dr", "打蘭", "stone", "ton", "tons", "兩", "两", "錢", "钱", "擔", "担"
    ]
  },
  length: {
    recommended: [
      "公尺", "米", "meter", "meters", "metre", "metres", "公里", "千米", "km",
      "kilometer", "kilometers", "kilometre", "kilometres", "分米", "公寸",
      "公分", "厘米", "cm", "centimeter", "centimeters", "centimetre", "centimetres",
      "公釐", "公厘", "毫米", "mm", "millimeter", "millimeters", "millimetre", "millimetres",
      "微米", "µm", "μm", "micrometer", "micrometers", "micrometre", "micrometres", "micron", "microns",
      "奈米", "納米", "纳米", "nm", "nanometer", "nanometers", "nanometre", "nanometres",
      "皮米", "picometer", "picometers", "埃米", "angstrom", "ångström", "Å",
      "英吋", "英寸", "吋", "inch", "inches", "英呎", "英尺", "呎", "ft", "ft.", "foot", "feet",
      "英碼", "英码", "yd", "yd.", "yard", "yards", "英里", "英哩", "mi", "mi.", "mile", "miles",
      "海里", "海浬", "浬", "nmi", "nautical mile", "nautical miles",
      "台尺", "臺尺", "市尺", "台寸", "臺寸", "市寸", "市丈", "市里",
      "測量英尺", "survey foot", "survey feet", "測鏈", "furlong", "furlongs", "弗隆",
      "密耳", "光年", "light year", "light years", "天文單位", "天文单位",
      "秒差距", "parsec", "parsecs", "千秒差距", "百萬秒差距", "百万秒差距", "十億秒差距",
      "kpc", "Mpc", "Gpc", "派卡", "pica", "印刷點", "排版點"
    ],
    optional: [
      "m", "in", "in.", "dm", "dam", "hm", "um", "pm", "fm", "埃", "mil", "au", "ly", "l. y.", "pc",
      "chain", "ch", "rod", "rd", "point", "points", "尺", "寸", "丈", "里", "碼", "码", "哩"
    ]
  },
  volume: {
    recommended: [
      "公升", "升", "L", "liter", "liters", "litre", "litres", "分升", "公合", "dL",
      "厘升", "cL", "毫升", "毫公升", "mL", "milliliter", "milliliters", "millilitre", "millilitres",
      "微升", "微公升", "µL", "μL", "uL", "奈升", "納升", "纳升", "nL", "皮升", "pL", "千升", "千公升", "kL",
      "立方公尺", "立方米", "m³", "m^3", "cubic metre", "cubic meter", "cubic metres", "cubic meters",
      "立方分米", "立方公寸", "dm³", "dm3", "dm^3",
      "立方公分", "立方厘米", "cm³", "cm3", "cm^3", "cc", "cubic centimeter", "cubic centimeters",
      "立方毫米", "立方公厘", "立方公釐", "mm³", "mm3", "mm^3", "立方公里", "km³", "km^3",
      "立方英吋", "立方英寸", "in³", "in3", "in^3", "cu in", "cu. in.", "cubic inch", "cubic inches",
      "立方英尺", "立方英呎", "ft³", "ft3", "ft^3", "cu ft", "cu. ft.", "cubic foot", "cubic feet",
      "立方英碼", "立方碼", "yd³", "yd3", "yd^3", "cu yd", "cubic yard", "cubic yards", "立方英里", "mi³",
      "品脫", "品脱", "pint", "pints", "液量品脫", "美制品脫", "英制品脫", "美製品脫", "英製品脫",
      "夸脫", "夸脱", "quart", "quarts", "液量夸脫", "英制夸脫", "美制夸脫", "英製夸脫", "美製夸脫",
      "加侖", "加仑", "gallon", "gallons", "英制加侖", "美制加侖", "英製加侖", "美製加侖", "英加侖", "美加侖",
      "液量盎司", "液體盎司", "液体盎司", "液盎司", "美制液量盎司", "英制液量盎司",
      "fl oz", "fl. oz.", "fluid ounce", "fluid ounces", "液量打蘭", "fl dr", "gill", "gills",
      "蒲式耳", "bushel", "bushels", "石油桶", "油桶", "bbl",
      "teaspoon", "teaspoons", "tablespoon", "tablespoons", "tsp", "tsp.", "tbsp", "tbsp.",
      "市升", "市合", "市斗", "市石"
    ],
    optional: [
      "pt", "pt.", "qt", "qt.", "gal", "gal.", "bu", "gi", "m3", "杯", "cup", "cups", "量杯",
      "勺", "匙", "茶匙", "湯匙", "汤匙", "大匙", "小匙", "大勺", "小勺", "斗", "石", "合"
    ]
  },
  currency: {
    recommended: ["元", "新臺幣", "新台幣", "臺幣", "台幣", "美元", "美金", "人民幣", "歐元", "港幣",
      "日圓", "日元", "英鎊", "韓元"],
    optional: ["TWD", "NTD", "USD", "CNY", "RMB", "EUR", "HKD", "JPY", "GBP", "KRW", "圓", "塊", "角", "分"]
  },
  science: {
    recommended: ["焦耳", "千焦耳", "莫爾", "莫耳", "毫莫爾", "毫莫耳", "伏特", "安培", "瓦特", "歐姆",
      "帕斯卡", "赫茲", "分貝"],
    optional: ["J", "kJ", "mol", "mmol", "V", "A", "W", "Pa", "Hz", "dB", "摩爾"]
  },
  count: {
    recommended: ["匹馬", "匹布"],
    optional: ["頭牛", "隻羊", "本書", "輛車"]
  }
};
