import json

with open("swaps.json", encoding="utf-8") as f:
	data = json.load(f)


def top_replacements(data, n, excluded=()):
	result = {}
	current_dps = data["current_dps"]
	for slot, resultats in data["swaps"].items():
		items = []
		result[slot] = {}
		for name, dps in resultats.items():
			if name in excluded:
				continue
			gain = (dps - current_dps) / current_dps * 100
			if gain <= 0:
				continue
			items.append((name, dps, gain))
		sorted_items = sorted(items, key=lambda item: item[2], reverse=True)
		result[slot] = sorted_items[:n]
	return result
print(top_replacements(data, 5))
print(top_replacements(data, 5, excluded=["Extraction"]))