"""
Chicago 77 official community areas, and the 9 "sides" (regions) of the city
they belong to. The crime data only has the community area number; this lookup
adds a readable name and a region so the dashboard can filter by region.
"""

COMMUNITY_AREAS = {
    1: "Rogers Park", 2: "West Ridge", 3: "Uptown", 4: "Lincoln Square", 5: "North Center",
    6: "Lake View", 7: "Lincoln Park", 8: "Near North Side", 9: "Edison Park", 10: "Norwood Park",
    11: "Jefferson Park", 12: "Forest Glen", 13: "North Park", 14: "Albany Park", 15: "Portage Park",
    16: "Irving Park", 17: "Dunning", 18: "Montclare", 19: "Belmont Cragin", 20: "Hermosa",
    21: "Avondale", 22: "Logan Square", 23: "Humboldt Park", 24: "West Town", 25: "Austin",
    26: "West Garfield Park", 27: "East Garfield Park", 28: "Near West Side", 29: "North Lawndale",
    30: "South Lawndale", 31: "Lower West Side", 32: "Loop", 33: "Near South Side", 34: "Armour Square",
    35: "Douglas", 36: "Oakland", 37: "Fuller Park", 38: "Grand Boulevard", 39: "Kenwood",
    40: "Washington Park", 41: "Hyde Park", 42: "Woodlawn", 43: "South Shore", 44: "Chatham",
    45: "Avalon Park", 46: "South Chicago", 47: "Burnside", 48: "Calumet Heights", 49: "Roseland",
    50: "Pullman", 51: "South Deering", 52: "East Side", 53: "West Pullman", 54: "Riverdale",
    55: "Hegewisch", 56: "Garfield Ridge", 57: "Archer Heights", 58: "Brighton Park",
    59: "McKinley Park", 60: "Bridgeport", 61: "New City", 62: "West Elsdon", 63: "Gage Park",
    64: "Clearing", 65: "West Lawn", 66: "Chicago Lawn", 67: "West Englewood", 68: "Englewood",
    69: "Greater Grand Crossing", 70: "Ashburn", 71: "Auburn Gresham", 72: "Beverly",
    73: "Washington Heights", 74: "Mount Greenwood", 75: "Morgan Park", 76: "O'Hare", 77: "Edgewater",
}

REGIONS = {
    "Far North Side": [1, 2, 3, 4, 9, 10, 11, 12, 13, 14, 76, 77],
    "Northwest Side": [15, 16, 17, 18, 19, 20],
    "North Side": [5, 6, 7, 21, 22],
    "Central": [8, 32, 33],
    "West Side": [23, 24, 25, 26, 27, 28, 29, 30, 31],
    "South Side": [34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 60, 69],
    "Southwest Side": [56, 57, 58, 59, 61, 62, 63, 64, 65, 66, 67, 68],
    "Far Southwest Side": [70, 71, 72, 73, 74, 75],
    "Far Southeast Side": [44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55],
}

AREA_TO_REGION = {area: region for region, areas in REGIONS.items() for area in areas}
