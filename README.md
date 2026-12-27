# 내집마련

전국 주택 공고, 정부 발표, 규제·대출 기준, 아파트 실거래가를 모아 보여 주는 개인 사이트입니다. 공공기관의 공식 사이트가 아닙니다.

- 약 1시간마다 GitHub Actions가 공개 자료를 모아 GitHub Pages에 올립니다.
- 내 정보, 관심 공고, 신청 기록, API 키는 연 사람의 브라우저에만 저장됩니다. 이 저장소로 오는 개인 정보는 없습니다.

## 켜는 방법

1. Settings → Pages → Source를 **GitHub Actions**로 바꿉니다.
2. (선택) Settings → Secrets and variables → Actions → New repository secret에서 이름 `BOARD_KEY`로 공공데이터포털 인증키를 넣습니다. 마이홈 공고와 전국 시세를 모을 때만 쓰고 사이트에는 나오지 않습니다.
3. Actions → 자료 모으기 → Run workflow를 누릅니다. 끝나면 주소가 나옵니다.

## 자료

- 국토교통부 실거래가, 마이홈: 공공데이터포털
- 정부 발표 제목: 정책브리핑(www.korea.kr), 공공누리 제1유형
- 공고: 청약홈, LH, SH, GH, iH, 대전도시공사, 전북개발공사, 서울 청년안심주택의 공개 공고. 원문 파일은 싣지 않고 각 기관 링크로 연결합니다.
- 지도 경계: 통계청 SGIS를 가공한 vuski/admdongkor(CC BY 4.0)
- 위치와 경로: © OpenStreetMap contributors(ODbL), OSRM

언론 기사는 싣지 않습니다. 자료를 내려야 하면 이 저장소의 Issues로 알려 주세요.
