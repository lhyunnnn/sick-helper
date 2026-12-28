import re
from datetime import date, datetime, time, timedelta, timezone
from math import cos, hypot, radians
from pathlib import Path
from urllib.parse import quote

import jpholiday
import pandas as pd
import streamlit as st

# 한국어 선택지: (일본어 문장, 한국어 문장)
# {한자|히라가나}로 쓰면 한자 아래에 히라가나가 작게 표시돼요.
SYMPTOMS = {
    "열": ("{熱|ねつ}があります。", "열이 납니다."),
    "기침": ("{咳|せき}が{出|で}ます。", "기침이 납니다."),
    "목 아픔": ("{喉|のど}が{痛|いた}いです。", "목이 아픕니다."),
    "무릎 통증": ("{膝|ひざ}が{痛|いた}いです。", "무릎이 아픕니다."),
    "복통": ("お{腹|なか}が{痛|いた}いです。", "배가 아픕니다."),
}
SINCE = {
    "오늘": ("{今日|きょう}から", "오늘부터"),
    "어제": ("{昨日|きのう}から", "어제부터"),
    "2~3일 전": ("{2|に}、{3|さん}{日|にち}{前|まえ}から", "2~3일 전부터"),
    "일주일 이상 전": ("{1週間|いっしゅうかん}{以上|いじょう}{前|まえ}から", "일주일 이상 전부터"),
}
SEVERITY = {
    "참을 만해요": ("{症状|しょうじょう}は{軽|かる}いです。", "증상은 가볍습니다."),
    "일상생활이 힘들어요": ("{日常生活|にちじょうせいかつ}がつらいです。", "일상생활이 힘듭니다."),
    "걷기 힘들어요": ("{歩|ある}くのがつらいです。", "걷기 힘듭니다."),
}
INSURANCE = {
    "있어요": ("{日本|にほん}の{健康保険|けんこうほけん}に{入|はい}っています。", "일본 건강보험이 있습니다."),
    "없어요": ("{日本|にほん}の{健康保険|けんこうほけん}に{入|はい}っていません。", "일본 건강보험이 없습니다."),
    "모르겠어요": (
        "{日本|にほん}の{健康保険|けんこうほけん}に{入|はい}っているか{分|わ}かりません。",
        "일본 건강보험이 있는지 모르겠습니다.",
    ),
}

# 증상별로 찾아볼 진료과: (일본어, 한국어)
DEPARTMENTS = {
    "열": [("内科", "내과")],
    "기침": [("内科", "내과"), ("呼吸器内科", "호흡기내과")],
    "목 아픔": [("耳鼻いんこう科", "이비인후과"), ("内科", "내과")],
    "무릎 통증": [("整形外科", "정형외과")],
    "복통": [("内科", "내과"), ("消化器内科", "소화기내과")],
}
# 출발할 곳의 대략적인 위도, 경도
STATIONS = {
    "신주쿠역": (35.6896, 139.7006),
    "신오쿠보역": (35.7013, 139.7000),
    "다카다노바바역": (35.7126, 139.7038),
    "니시신주쿠역": (35.6943, 139.6929),
    "와세다역": (35.7058, 139.7213),
    "가구라자카역": (35.7037, 139.7346),
    "요쓰야역": (35.6860, 139.7302),
}
JAPAN_TIME = timezone(timedelta(hours=9))
DAYS = "月火水木金土日"
DAYS_KOREAN = "월화수목금토일"


@st.cache_data
def load_hospitals():
    path = Path(__file__).parent / "hospitals.csv"
    text_columns = ["id", "closed_weeks", "closed_dates", "closed_note", "url", "reading"]
    return pd.read_csv(path, dtype={c: str for c in text_columns}, keep_default_na=False)


def find_open(hospitals, department, when, station):
    """when에 접수할 수 있는 병원을 의원 먼저, 가까운 순서로 돌려줘요."""
    day = "祝" if jpholiday.is_holiday(when.date()) else DAYS[when.weekday()]
    clock = when.strftime("%H:%M")
    week = str((when.day - 1) // 7 + 1)  # 이달의 몇째 주 요일인지
    today = when.strftime("%m-%d")

    found = hospitals[
        (hospitals["department"] == department)
        & (hospitals["day"] == day)
        & (hospitals["start"] <= clock)
        & (clock < hospitals["end"])
    ]
    closed = found["closed_weeks"].str.contains(week) | found["closed_dates"].str.contains(today)
    found = found[~closed].copy()

    # 위도 1도는 약 111km. 직선거리라서 실제 걷는 거리는 더 길어요.
    lat, lon = STATIONS[station]
    found["km"] = [
        hypot((a - lat) * 111, (b - lon) * 111 * cos(radians(lat)))
        for a, b in zip(found["lat"], found["lon"])
    ]
    found = found.sort_values("end", ascending=False).drop_duplicates("id")
    return found.sort_values(["type", "km"], key=lambda c: c == "병원" if c.name == "type" else c)


def furigana(text):
    """{한자|히라가나}를 한자 아래에 히라가나가 붙는 HTML로 바꿔요."""
    ruby = r'<ruby style="ruby-position:under">\1<rt>\2</rt></ruby>'
    return re.sub(r"\{(.+?)\|(.+?)\}", ruby, text)


st.title("혼자 아플 때 도우미")
st.caption("병명을 진단하지 않아요. 증상을 일본어로 전하는 것을 도와줘요.")

# 1. 응급 확인
st.header("1. 응급 확인")
st.write("숨쉬기 어려움, 심한 가슴 통증, 흐려지는 의식, 갑작스러운 마비, 멈추지 않는 출혈")
emergency = st.radio("지금 이 중 하나라도 있나요?", ["있어요", "없어요"], index=None)

if emergency == "있어요":
    st.error("지금 바로 119에 전화하세요. 「救急です」(큐-큐-데스, 구급입니다)라고 말하세요.")
    st.stop()
if emergency is None:
    st.stop()

# 2. 증상 고르기
st.header("2. 증상 고르기")
symptom = st.selectbox("어디가 아픈가요?", list(SYMPTOMS))
since = st.radio("언제부터인가요?", list(SINCE))
severity = st.radio("얼마나 심한가요?", list(SEVERITY))
insurance = st.radio("일본 의료보험이 있나요?", list(INSURANCE))

# 3. 접수 카드
lines = [
    ("{日本語|にほんご}が{話|はな}せません。", "일본어를 하지 못합니다."),
    (
        SINCE[since][0] + SYMPTOMS[symptom][0],
        SINCE[since][1] + " " + SYMPTOMS[symptom][1],
    ),
    SEVERITY[severity],
    INSURANCE[insurance],
    ("{費用|ひよう}はだいたいいくらですか。", "비용이 대략 얼마인가요?"),
]

st.header("3. 접수 카드")
st.write("병원 접수창구에서 이 화면을 보여주세요.")
with st.container(border=True):
    title = furigana("{受付|うけつけ}の{方|かた}へ")
    st.html(f'<div style="font-size:1.6rem">{title}</div>')
    for japanese, korean in lines:
        st.html(f'<div style="font-size:1.3rem; line-height:2">{furigana(japanese)}</div>')
        st.caption(korean)

# 4. 병원 찾기
st.header("4. 병원 찾기")
department = st.radio(
    "어느 진료과를 찾을까요? 잘 모르겠으면 첫 번째를 고르세요.",
    DEPARTMENTS[symptom],
    format_func=lambda d: f"{d[1]}({d[0]})",
)
station = st.selectbox("어디에서 출발하나요?", list(STATIONS))

if st.radio("언제 갈까요?", ["지금", "날짜와 시간 고르기"]) == "지금":
    when = datetime.now(JAPAN_TIME)
else:
    chosen_date = st.date_input("날짜", datetime.now(JAPAN_TIME).date(), min_value=date(2026, 1, 1))
    chosen_time = st.time_input("시간 (일본 시간)", time(10, 0))
    when = datetime.combine(chosen_date, chosen_time)

results = find_open(load_hospitals(), department[0], when, station)

holiday = " 공휴일" if jpholiday.is_holiday(when.date()) else ""
st.write(
    f"**{when.month}월 {when.day}일({DAYS_KOREAN[when.weekday()]}{holiday}) {when:%H:%M}**에 "
    f"접수할 수 있는 곳: **{len(results)}곳**"
)
st.warning("쉬는 날이나 시간이 바뀌었을 수 있어요. 가기 전에 꼭 전화나 홈페이지로 확인하세요.")
if (when.month, when.day) >= (12, 29) or (when.month, when.day) <= (1, 3):
    st.warning("연말연시에는 쉬는 병원이 많아요. 목록에 있어도 휴진일 수 있어요.")

if results.empty:
    st.info("조건에 맞는 곳이 없어요. 시간을 바꾸거나, 망설여지면 구급 상담 #7119에 전화하세요.")

for hospital in results.head(5).to_dict("records"):
    with st.container(border=True):
        st.markdown(f"**{hospital['name']}**")
        st.caption(hospital["reading"])
        st.write(f"직선거리 약 {hospital['km']:.1f}km · {hospital['end']}까지 (병원 신고 기준)")
        st.write(hospital["address"])
        if hospital["type"] == "병원":
            st.info("큰 병원은 소개장이 없으면 추가 요금이 붙을 수 있어요.")
        if hospital["closed_note"]:
            st.caption(f"병원이 적은 휴진 안내: {hospital['closed_note']}")
        place = quote(f"{hospital['name']} {hospital['address']}")
        st.link_button("지도와 전화번호 보기", f"https://www.google.com/maps/search/?api=1&query={place}")
        if hospital["url"].startswith("http"):
            st.link_button("홈페이지", hospital["url"])

st.caption(
    "출처: 厚生労働省 [医療情報ネット オープンデータ]"
    "(https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/kenkou_iryou/iryou/newpage_43373.html)"
    "(2026년 12월 1일 기준)를 가공해 작성, PDL1.0"
)
