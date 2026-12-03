"""英雄典型位置映射（按 hero_id 升序，已按当前版本手动校准）"""
# 1=Carry, 2=Mid, 3=Offlane, 4=Soft Support, 5=Hard Support
# 列表 [a, b] 表示 a 为主位置、b 为次选；HERO_SECONDARY 为完整的位置可能集合

HERO_PRIMARY: dict[int, int] = {
    1: 1,   # Anti-Mage 敌法师
    2: 3,   # Axe 斧王
    3: 4,   # Bane 祸乱之源
    4: 1,   # Bloodseeker 血魔
    5: 5,   # Crystal Maiden 水晶室女
    6: 1,   # Drow Ranger 卓尔游侠
    7: 4,   # Earthshaker 撼地者
    8: 1,   # Juggernaut 主宰
    9: 4,   # Mirana 米拉娜
    10: 1,   # Morphling 变体精灵
    11: 2,   # Shadow Fiend 影魔
    12: 1,   # Phantom Lancer 幻影长矛手
    13: 2,   # Puck 帕克
    14: 2,   # Pudge 帕吉
    15: 3,   # Razor 剃刀
    16: 3,   # Sand King 沙王
    17: 2,   # Storm Spirit 风暴之灵
    18: 1,   # Sven 斯温
    19: 1,   # Tiny 小小
    20: 4,   # Vengeful Spirit 复仇之魂
    21: 3,   # Windranger 风行者
    22: 2,   # Zeus 宙斯
    23: 2,   # Kunkka 昆卡
    25: [2, 1],   # Lina 莉娜
    26: 4,   # Lion 莱恩
    27: 4,   # Shadow Shaman 暗影萨满
    28: [3, 2],   # Slardar 斯拉达
    29: 3,   # Tidehunter 潮汐猎人
    30: [4, 5],   # Witch Doctor 巫医
    31: [4, 5],   # Lich 巫妖
    32: 4,   # Riki 力丸
    33: 3,   # Enigma 谜团
    34: 2,   # Tinker 修补匠
    35: 2,   # Sniper 狙击手
    36: 2,   # Necrophos 瘟疫法师
    37: 5,   # Warlock 术士
    38: [3, 2],   # Beastmaster 兽王
    39: 2,   # Queen of Pain 痛苦女王
    40: 4,   # Venomancer 剧毒术士
    41: 1,   # Faceless Void 虚空假面
    42: 3,   # Wraith King 冥魂大帝
    43: 2,   # Death Prophet 死亡先知
    44: 1,   # Phantom Assassin 幻影刺客
    45: [4, 5],   # Pugna 帕格纳
    46: 2,   # Templar Assassin 圣堂刺客
    47: 2,   # Viper 冥界亚龙
    48: 1,   # Luna 露娜
    49: [3, 2],   # Dragon Knight 龙骑士
    50: [4, 5],   # Dazzle 戴泽
    51: 3,   # Clockwerk 发条技师
    52: 2,   # Leshrac 拉席克
    53: 3,   # Nature's Prophet 先知
    54: 1,   # Lifestealer 噬魂鬼
    55: 3,   # Dark Seer 黑暗贤者
    56: 1,   # Clinkz 克林克兹
    57: [4, 5],   # Omniknight 全能骑士
    58: [5, 4],   # Enchantress 魅惑魔女
    59: 2,   # Huskar 哈斯卡
    60: 3,   # Night Stalker 暗夜魔王
    61: 3,   # Broodmother 育母蜘蛛
    62: 4,   # Bounty Hunter 赏金猎人
    63: 1,   # Weaver 编织者
    64: [5, 4],   # Jakiro 杰奇洛
    65: [3, 4],   # Batrider 蝙蝠骑士
    66: 5,   # Chen 陈
    67: 1,   # Spectre 幽鬼
    68: [4, 5],   # Ancient Apparition 远古冰魄
    69: 3,   # Doom 末日使者
    70: 1,   # Ursa 熊战士
    71: 4,   # Spirit Breaker 裂魂人
    72: 1,   # Gyrocopter 矮人直升机
    73: 1,   # Alchemist 炼金术士
    74: 2,   # Invoker 祈求者
    75: 5,   # Silencer 沉默术士
    76: 2,   # Outworld Destroyer 殁境神蚀者
    77: 1,   # Lycan 狼人
    78: 3,   # Brewmaster 酒仙
    79: [4, 5],   # Shadow Demon 暗影恶魔
    80: 1,   # Lone Druid 德鲁伊
    81: 1,   # Chaos Knight 混沌骑士
    82: 2,   # Meepo 米波
    83: 4,   # Treant Protector 树精卫士
    84: 4,   # Ogre Magi 食人魔魔法师
    85: [4, 3],   # Undying 不朽尸王
    86: 4,   # Rubick 拉比克
    87: 5,   # Disruptor 干扰者
    88: 4,   # Nyx Assassin 司夜刺客
    89: 1,   # Naga Siren 娜迦海妖
    90: [4, 2],   # Keeper of the Light 光之守卫
    91: 4,   # Io 艾欧
    92: 4,   # Visage 维萨吉
    93: 1,   # Slark 斯拉克
    94: 1,   # Medusa 美杜莎
    95: 1,   # Troll Warlord 巨魔战将
    96: 3,   # Centaur Warrunner 半人马战行者
    97: 3,   # Magnus 马格纳斯
    98: 3,   # Timbersaw 伐木机
    99: 3,   # Bristleback 钢背兽
    100: 4,   # Tusk 巨牙海民
    101: [4, 2],   # Skywrath Mage 天怒法师
    102: 3,   # Abaddon 亚巴顿
    103: 5,   # Elder Titan 上古巨神
    104: 3,   # Legion Commander 军团指挥官
    105: 4,   # Techies 工程师
    106: 2,   # Ember Spirit 灰烬之灵
    107: 4,   # Earth Spirit 大地之灵
    108: 3,   # Underlord 孽主
    109: 1,   # Terrorblade 恐怖利刃
    110: [4, 5],   # Phoenix 凤凰
    111: [5, 4],   # Oracle 神谕者
    112: [5, 4],   # Winter Wyvern 寒冬飞龙
    113: 2,   # Arc Warden 天穹守望者
    114: 3,   # Monkey King 齐天大圣
    119: 4,   # Dark Willow 邪影芳灵
    120: 2,   # Pangolier 石鳞剑士
    121: 4,   # Grimstroke 天涯墨客
    123: 4,   # Hoodwink 森海飞霞
    126: 2,   # Void Spirit 虚无之灵
    128: [4, 2],   # Snapfire 电炎绝手
    129: 3,   # Mars 玛尔斯
    131: 4,   # Ringmaster 百戏大王
    135: 3,   # Dawnbreaker 破晓辰星
    136: 4,   # Marci 玛西
    137: 3,   # Primal Beast 兽
    138: 1,   # Muerta 琼英碧灵
    145: 3,   # Kez 凯
    155: 3,   # Largo Largo
}

HERO_SECONDARY: dict[int, list[int]] = {
    1: [2],   # Anti-Mage 敌法师
    2: [4],   # Axe 斧王
    3: [5, 3],   # Bane 祸乱之源
    4: [3, 2],   # Bloodseeker 血魔
    5: [4],   # Crystal Maiden 水晶室女
    7: [5, 3, 2],   # Earthshaker 撼地者
    8: [2, 3],   # Juggernaut 主宰
    9: [2, 3],   # Mirana 米拉娜
    11: [1],   # Shadow Fiend 影魔
    13: [3, 4],   # Puck 帕克
    14: [4, 5, 1, 3],   # Pudge 帕吉
    15: [1, 2],   # Razor 剃刀
    16: [4, 2],   # Sand King 沙王
    17: [1],   # Storm Spirit 风暴之灵
    18: [2, 3],   # Sven 斯温
    19: [2, 3],   # Tiny 小小
    20: [3, 5],   # Vengeful Spirit 复仇之魂
    21: [2, 4, 1, 5],   # Windranger 风行者
    22: [4, 5],   # Zeus 宙斯
    23: [4, 3],   # Kunkka 昆卡
    25: [4],   # Lina 莉娜
    26: [5, 2],   # Lion 莱恩
    27: [5],   # Shadow Shaman 暗影萨满
    28: [1],   # Slardar 斯拉达
    29: [4, 1],   # Tidehunter 潮汐猎人
    30: [5],   # Witch Doctor 巫医
    31: [5],   # Lich 巫妖
    32: [2, 3, 5, 1],   # Riki 力丸
    33: [4],   # Enigma 谜团
    34: [4],   # Tinker 修补匠
    35: [1],   # Sniper 狙击手
    36: [1, 3],   # Necrophos 瘟疫法师
    37: [4],   # Warlock 术士
    38: [1],   # Beastmaster 兽王
    39: [4, 3, 1],   # Queen of Pain 痛苦女王
    40: [3, 5],   # Venomancer 剧毒术士
    41: [3],   # Faceless Void 虚空假面
    42: [1, 2, 4],   # Wraith King 冥魂大帝
    43: [3],   # Death Prophet 死亡先知
    46: [1],   # Templar Assassin 圣堂刺客
    47: [3, 1],   # Viper 冥界亚龙
    48: [2],   # Luna 露娜
    49: [1],   # Dragon Knight 龙骑士
    50: [5],   # Dazzle 戴泽
    51: [2, 4],   # Clockwerk 发条技师
    52: [3, 4],   # Leshrac 拉席克
    53: [1, 2, 4],   # Nature's Prophet 先知
    54: [3],   # Lifestealer 噬魂鬼
    55: [4],   # Dark Seer 黑暗贤者
    56: [2, 3, 4],   # Clinkz 克林克兹
    57: [3],   # Omniknight 全能骑士
    58: [3],   # Enchantress 魅惑魔女
    59: [3],   # Huskar 哈斯卡
    60: [2, 1],   # Night Stalker 暗夜魔王
    61: [2, 1],   # Broodmother 育母蜘蛛
    62: [5],   # Bounty Hunter 赏金猎人
    63: [4],   # Weaver 编织者
    64: [5],   # Jakiro 杰奇洛
    65: [5],   # Batrider 蝙蝠骑士
    66: [4],   # Chen 陈
    68: [5],   # Ancient Apparition 远古冰魄
    69: [1, 2],   # Doom 末日使者
    70: [2, 3],   # Ursa 熊战士
    71: [3],   # Spirit Breaker 裂魂人
    72: [2, 4],   # Gyrocopter 矮人直升机
    73: [3, 2],   # Alchemist 炼金术士
    74: [1, 3, 4],   # Invoker 祈求者
    75: [4, 2],   # Silencer 沉默术士
    77: [2, 3],   # Lycan 狼人
    78: [4],   # Brewmaster 酒仙
    80: [3, 2],   # Lone Druid 德鲁伊
    81: [3],   # Chaos Knight 混沌骑士
    82: [1, 3],   # Meepo 米波
    83: [5, 3],   # Treant Protector 树精卫士
    84: [2, 5, 3],   # Ogre Magi 食人魔魔法师
    85: [5],   # Undying 不朽尸王
    86: [5],   # Rubick 拉比克
    87: [4],   # Disruptor 干扰者
    88: [3, 5],   # Nyx Assassin 司夜刺客
    89: [4, 2],   # Naga Siren 娜迦海妖
    90: [5],   # Keeper of the Light 光之守卫
    91: [2, 1, 5],   # Io 艾欧
    92: [3],   # Visage 维萨吉
    93: [2, 3],   # Slark 斯拉克
    95: [2],   # Troll Warlord 巨魔战将
    97: [4, 2, 1],   # Magnus 马格纳斯
    99: [1, 2],   # Bristleback 钢背兽
    100: [5, 3],   # Tusk 巨牙海民
    101: [5],   # Skywrath Mage 天怒法师
    102: [1, 5, 4],   # Abaddon 亚巴顿
    103: [4],   # Elder Titan 上古巨神
    104: [1, 2],   # Legion Commander 军团指挥官
    105: [5, 3],   # Techies 工程师
    106: [1, 3],   # Ember Spirit 灰烬之灵
    107: [5, 2, 3],   # Earth Spirit 大地之灵
    108: [4],   # Underlord 孽主
    110: [3],   # Phoenix 凤凰
    113: [1],   # Arc Warden 天穹守望者
    114: [1, 2],   # Monkey King 齐天大圣
    119: [5, 2, 3],   # Dark Willow 邪影芳灵
    120: [3, 4],   # Pangolier 石鳞剑士
    121: [5, 2],   # Grimstroke 天涯墨客
    123: [5, 3, 2],   # Hoodwink 森海飞霞
    126: [3, 1],   # Void Spirit 虚无之灵
    128: [5],   # Snapfire 电炎绝手
    131: [5],   # Ringmaster 百戏大王
    135: [5, 4],   # Dawnbreaker 破晓辰星
    136: [2, 1, 3],   # Marci 玛西
    137: [4],   # Primal Beast 兽
    138: [4, 2],   # Muerta 琼英碧灵
    145: [1, 2],   # Kez 凯
}


def guess_position(hero_id: int, gpm: int, team_players: list[dict]) -> int:
    """已废弃——实际逻辑见 position_detector.py"""
    primary = HERO_PRIMARY.get(hero_id)
    if primary is None:
        sorted_by_gpm = sorted(team_players, key=lambda x: x.get("gold_per_min", 0), reverse=True)
        for i, tp in enumerate(sorted_by_gpm):
            if tp.get("hero_id") == hero_id:
                return i + 1
        return 3
    return primary
