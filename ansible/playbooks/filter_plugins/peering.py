"""Strict shapes for Apsara RPC responses. Never infer absence from errors."""
import json
import ipaddress


def page(doc, outer, inner):
    rows = doc[outer]
    if isinstance(rows, dict):
        rows = rows[inner]
    if (not isinstance(rows, list) or doc.get("NextToken") or doc.get("PageNumber", 1) != 1
            or type(doc.get("TotalCount")) is not int or doc["TotalCount"] != len(rows)):
        raise ValueError("incomplete cloud inventory")
    return rows


def one(rows):
    if len(rows) != 1:
        raise ValueError("expected exactly one resource")
    return rows[0]


def topology(results, context):
    by_id = {}
    for r in results:
        value = json.loads(r["stdout"])
        vpc = r["item"][1]
        if r["item"][0] == "DescribeVpcs":
            obj = one(page(value, "Vpcs", "Vpc"))
            if obj["VpcId"] != vpc:
                raise ValueError("VPC mismatch")
            by_id[vpc] = dict(vpc=vpc, router=obj["VRouterId"], cidr=obj["CidrBlock"])
        else:
            tables = page(value, "RouterTableList", "RouterTableListType")
            table = one([t for t in tables if t["RouteTableType"] == "System"])
            if table["VpcId"] != vpc:
                raise ValueError("table mismatch")
            by_id[vpc]["table"] = table["RouteTableId"]
    op, mr = list(by_id.values())
    if (not all(op.values()) or not all(mr.values()) or op["router"] == mr["router"]
            or op["table"] == mr["table"] or mr["cidr"] != context["mirror_cidr"]
            or not all(context.values()) or context["platform"] != "apsara"):
        raise ValueError("invalid peering boundary")
    if not ipaddress.ip_network(context["source"]).subnet_of(ipaddress.ip_network(op["cidr"])):
        raise ValueError("source outside VPC")
    return dict(context, operator=op, mirror=mr)


def pair(doc, network, expected=None, state="Active"):
    rows = page(doc, "RouterInterfaceSet", "RouterInterfaceType")
    a, b = network["operator"]["router"], network["mirror"]["router"]
    rows = [r for r in rows if b in (r["RouterId"], r.get("OppositeRouterId"))
            or r["RouterInterfaceId"] in (expected or [])]
    if not rows:
        return []
    if len(rows) != 2:
        raise ValueError("ambiguous mirror interfaces")
    result = []
    for source, dest, role in [(a, b, "InitiatingSide"), (b, a, "AcceptingSide")]:
        obj = one([r for r in rows if r["RouterId"] == source and r["Role"] == role])
        if (obj["OppositeRouterId"] != dest or obj["Status"] != state
                or obj.get("OppositeRegionId", network["region"]) != network["region"]):
            raise ValueError("wrong router or connection state")
        result.append(obj)
    ids = [r["RouterInterfaceId"] for r in result]
    if not all(ids) or len(set(ids)) != 2 or ids[::-1] != [r["OppositeInterfaceId"] for r in result]:
        raise ValueError("nonreciprocal peering")
    return ids


def routes(results, ids):
    found = []
    for i, r in enumerate(results):
        doc = json.loads(r["stdout"])
        entries = doc["RouteEntrys"]
        if isinstance(entries, dict):
            entries = entries["RouteEntry"]
        if (not isinstance(entries, list) or doc.get("NextToken") or doc.get("PageNumber", 1) != 1
                or doc.get("TotalCount", len(entries)) != len(entries)):
            raise ValueError("partial routes")
        if not ids and not entries:
            continue
        entry = one(entries)
        hops = entry["NextHops"]
        hop = one(hops["NextHop"] if isinstance(hops, dict) else hops)
        if (entry["RouteTableId"] != r["item"]["table"] or entry["DestinationCidrBlock"] != r["item"]["dest"]
                or hop["NextHopType"] != "RouterInterface" or hop["NextHopId"] != ids[i]
                or not entry["RouteEntryId"]):
            raise ValueError("foreign route")
        found.append(entry["RouteEntryId"])
    if len(results) != 2 or len(found) != len(ids) or len(set(found)) != len(found):
        raise ValueError("partial route pair")
    return found


def gone(doc, ids):
    rows = page(doc, "RouterInterfaceSet", "RouterInterfaceType")
    return not any(r["RouterInterfaceId"] in ids for r in rows)


class FilterModule:
    def filters(self):
        return dict(peer_topology=topology, peer_pair=pair, peer_routes=routes, peer_gone=gone)
