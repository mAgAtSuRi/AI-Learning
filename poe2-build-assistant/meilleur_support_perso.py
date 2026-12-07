import sys
import asyncio
import random, time, json
from test_avant_apres import decode_pob_code, read_stats
from pob_mcp.bridge import BridgeError, BridgeManager
from pob_mcp.locate import locate_luajit, locate_pob
from pathlib import Path

def find_gem(liste, champ, nom):
	for dic in liste:
		if dic.get(champ) == nom:
			return dic
	return None

def find_groupe_principal(skills):
	"""Trouver le groupe principal"""
	for groupe in skills["socketGroups"]:
		if groupe["index"] == skills["mainSocketGroup"]:
			groupe_principal = groupe
			return groupe_principal
	print('groupe not found')
	return None

def get_supports(groupe_principal):
	gems = []
	for gem in groupe_principal["gems"]:
		gem_id = gem.get("skillId") or ""
		if not gem_id.startswith("Support"):
			continue
		gems.append(gem)
	return gems

def family(name):
	"""Return name of gem without the level"""
	numbers = ["I", "II", "III", "IV", "V"]
	split = name.split()
	if split[-1] not in numbers:
		return name
	return " ".join(split[:-1])

def best_set(sorted_list, excluded):
	chosen = []
	families_used = set()
	for gem in sorted_list:
		if gem["m"] <= 1 or gem["name"] in excluded or family(gem["name"]) in families_used:
			continue
		chosen.append(gem)
		families_used.add(family(gem["name"]))
		if len(chosen) >= 5:
			break
	return chosen

def print_tableau(sorted_all_combinaison, n):
	for rang, ligne in enumerate(sorted_all_combinaison[:n], 1):
		print(f"{rang:<5}{ligne['name']:<40}{ligne['m']:>12,.3f}")

def predict_dps(k, mult_list):
	total_dps = k
	for mult in mult_list:
		total_dps *= mult
	return total_dps

def random_set(pool, n):
	"""Return a random set of n gems from the pool (of different families)"""
	chosen = random.sample(pool, n)
	while len({family(gem["name"]) for gem in chosen}) != n:
		chosen = random.sample(pool, n)
	return chosen

async def load_build(bridge, source):
	"""load current pob build"""
	path = Path(source)
	if path.suffix.lower() == ".txt" and path.is_file():
		source = path.read_text(encoding="utf-8").strip()

	print("Chargement du build...")
	xml = source if source.lstrip().startswith(("<?xml", "<PathOfBuilding")) else decode_pob_code(source)
	await bridge.call("load_build_xml", {"xml": xml, "name": "mon-build"})

	await bridge.call("set_config", {"var": "conditionFullMana", "value": True})
	await bridge.call("set_config", {"var": "multiplierNonInstantSpellCastRecently", "value": 3})

async def measure_skill_dps(bridge, group_num, gem_list):
	"""measure dps of a skill by deactivatinbg and reactivating the gem"""
	for gem in gem_list:
		params = {"groupIndex": group_num, "gemIndex": gem["index"]}
		await bridge.call("set_gem", {**params, "enabled": False})

	without_gem = await read_stats(bridge)
	for gem in gem_list:
		params = {"groupIndex": group_num, "gemIndex": gem["index"]}
		await bridge.call("set_gem", {**params, "enabled": True})

	dps_without_gem = without_gem['CombinedDPS']
	return dps_without_gem

async def list_candidates(bridge, groupe_principal):
	"""Return all gems available"""
	gem_id_used = set()
	for gem in groupe_principal["gems"]:
		gem_id_used.add(gem["gemId"])
	all_valid_gems = await bridge.call("list_valid_supports", {"groupIndex": groupe_principal["index"]})
	gem_available = []
	for gem in all_valid_gems["supports"]:
		if gem["gemId"] not in gem_id_used:
			gem_available.append(gem)
	return gem_available

async def measure_present(bridge, group_num, gems):
	"""Return dic storing value of dps without the corresponding gem"""
	dps_without_gem = {}
	for gem in gems:
		dps = await measure_skill_dps(bridge, group_num, [gem])
		dps_without_gem[gem["nameSpec"]] = dps
	return dps_without_gem
	
async def change_gem(bridge, group_num, old_gem, new_gem):
	"""Change a gem by another one and return the new dps"""
	params = {"groupIndex": group_num, "gemIndex": old_gem["index"]}
	await bridge.call("set_gem", {**params, "enabled": False})

	ajout = await bridge.call("add_gem", {"groupIndex": group_num, "gemId": new_gem["gemId"]})
	new_dps = await read_stats(bridge)

	await bridge.call("remove_gem", {"groupIndex": group_num, "gemIndex": ajout["gemIndex"]})
	await bridge.call("set_gem", {**params, "enabled": True})
	return new_dps["CombinedDPS"]

async def compute_multipliers(bridge, groupe_num, candidates, gems, dps_without_gem, start_dps):
	"""return all combinaison"""
	all_combinaison = []
	old_gem = find_gem(gems, "nameSpec", "Chaos Mastery")
	if old_gem is None:
		print("Chaos Mastery not found")
		return []

	# All candidates
	for gem in candidates:
		new_dps = await change_gem(bridge, groupe_num, old_gem, gem)
		m = new_dps / dps_without_gem[old_gem["nameSpec"]]
		dic = {"name": gem["name"], "m": m, "gemId": gem["gemId"], "present": False}
		all_combinaison.append(dic)

	# Add the m for the 5 gems already used
	for gem in gems:
		m = start_dps / dps_without_gem[gem["nameSpec"]]
		all_combinaison.append(({"name": gem["nameSpec"], "m": m, "gemId": gem["gemId"], "present": True}))
	
	return all_combinaison

async def measure_set(bridge, groupe_num, current_gems, new_gems):
	"""Return dps of skill with new gems"""
	for gem in current_gems:
		params = {"groupIndex": groupe_num, "gemIndex": gem["index"]}
		await bridge.call("set_gem", {**params, "enabled": False})
	
	gems_index = []

	for gem in new_gems:
		ajout = await bridge.call("add_gem", {"groupIndex": groupe_num, "gemId": gem["gemId"]})
		gems_index.append(ajout["gemIndex"])

	dps_new_gems = await read_stats(bridge)
	for index in reversed(gems_index):
		await bridge.call("remove_gem", {"groupIndex": groupe_num, "gemIndex": index})

	for gem in current_gems:
		params = {"groupIndex": groupe_num, "gemIndex": gem["index"]}
		await bridge.call("set_gem", {**params, "enabled": True})
	return dps_new_gems["CombinedDPS"]

async def measure_swaps(bridge, groupe_num, gems, candidates):
	"""Measure the dps of all swaps between gems and candidates"""
	swaps = {}
	for gem in gems:
		swaps[gem["nameSpec"]] = {}
		for candidate in candidates:
			new_dps = await change_gem(bridge, groupe_num, gem, candidate)
			swaps[gem["nameSpec"]][candidate["name"]] = new_dps
	return swaps

async def build_dataset(bridge, groupe_num, gems, pool, n_samples):
	"""Build a dataset of n_samples sets of gems from the pool"""
	start_time = time.time()
	dataset = []
	seen = set()
	while len(dataset) < n_samples:
		chosen = random_set(pool, 5)
		combinaison = tuple(sorted(g["name"] for g in chosen))
		if combinaison in seen:
			continue
		seen.add(combinaison)
		dps = await measure_set(bridge, groupe_num, gems, chosen)
		dataset.append({"gems": chosen, "dps": dps})
	end_time = time.time()
	with open("dataset.json", encoding="utf-8", mode="w") as f:
		json.dump(dataset, f, ensure_ascii=False, indent=1)
	print(f"Dataset built in {end_time - start_time:.2f} seconds")
	return dataset

async def analyse_build(bridge, source):
	await load_build(bridge, source)

	skills = await bridge.call("get_skills")

	groupe_principal = find_groupe_principal(skills)
	
	with_gem = await read_stats(bridge)
	print("DPS actuel :", with_gem['CombinedDPS'])
	
	gems_available = await list_candidates(bridge, groupe_principal)

	gems = get_supports(groupe_principal)
	dps_without_gem = await measure_present(bridge, groupe_principal["index"], gems)
	all_combinaison = await compute_multipliers(bridge, groupe_principal["index"], gems_available, gems, dps_without_gem, with_gem["CombinedDPS"])

	m_list = []
	for dic in all_combinaison:
		if dic["present"]:
			m_list.append(dic["m"])
	k = await measure_skill_dps(bridge, groupe_principal["index"], gems)
	total_dps = predict_dps(k, m_list)
	
	print(f'Base dps K: {k}')
	print(f'total dps: {total_dps}')

	sorted_all_combinaison = sorted(all_combinaison, key=lambda gem: gem["m"], reverse=True)

	pool = [g for g in all_combinaison if abs(g["m"] - 1) > 0.001 and g["m"] >= 0.5]
	# dataset = await build_dataset(bridge, groupe_principal["index"], gems, pool, 500)
	# print(dataset)

	data = {}
	swaps = await measure_swaps(bridge, groupe_principal["index"], gems, gems_available)
	data["current_dps"] = with_gem["CombinedDPS"]
	data["k"] = k
	data["dps_without_gem"] = dps_without_gem
	data["swaps"] = swaps
	with open("swaps.json", encoding="utf-8", mode="w") as f:
		json.dump(data, f, ensure_ascii=False, indent=1)

	for slot, resultats in swaps.items():
		print(slot, len(resultats))

	# print_tableau(sorted_all_combinaison, 15)

	check = await read_stats(bridge)
	if abs(check["CombinedDPS"] - with_gem["CombinedDPS"]) < 1e-6 * max(1.0, abs(with_gem["CombinedDPS"])):
		print("Build remis à son état de départ")
	else:
		print("Build pas réinitialisé")

async def calcul_dps(file):
	pob = locate_pob()
	luajit = locate_luajit()
	manager = BridgeManager(pob, luajit)
	try:
		bridge = await manager.primary()
		await analyse_build(bridge, file)
	except BridgeError as exc:
		print(f"\nErreur du pont PoB : {exc}")
		sys.exit(1)
	finally:
		await manager.close()

if __name__ == "__main__":
	asyncio.run(calcul_dps(sys.argv[1]))

