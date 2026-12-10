import json

with open("swaps.json", encoding="utf-8") as f:
	data = json.load(f)


def top_replacements(data, n, excluded=()):
	"""Return the n best gems in dps"""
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
# print(top_replacements(data, 5))
# print(top_replacements(data, 5, excluded=["Extraction"]))


def multipliers_for_slot(data, slot):
	"""Return the multipliers for all the available gems for the slot"""
	if slot not in data["swaps"]:
		raise KeyError(f"slot inconnu: {slot}")
	m_dic = {}
	for name, dps in data["swaps"][slot].items():
		m_dic[name] = dps / data["dps_without_gem"][slot]
	return m_dic

m = multipliers_for_slot(data, "Chaos Mastery")
print(m["Extraction"], m["Chaos Attunement"])   # ≈ 1.296  ≈ 1.180
print(len(m))                                   # 211