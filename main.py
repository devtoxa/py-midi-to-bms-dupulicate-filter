import os
from pydub import AudioSegment
import pretty_midi

# 1. 경로 설정 (원본 파일 위치 및 출력 경로)
WAV_DIR = "source/wav"
MIDI_DIR = "source/midi"
OUTPUT_DIR = os.path.join("output", "combined")

def int_to_36(n):
    """BMS용 36진수 변환 (01~ZZ, 최대 1295개 슬롯)"""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n > 1295:
        return "ZZ"
    return chars[(n // 36) % 36] + chars[n % 36]

def process_combined_bms():
    # 출력 폴더가 없으면 생성
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    # MIDI 파일 목록 가져오기
    midi_files = [f for f in os.listdir(MIDI_DIR) if f.lower().endswith(('.mid', '.midi'))]
    if not midi_files:
        print("MIDI 파일이 없습니다. source/midi 폴더를 확인하세요.")
        return

    all_notes = []         # (시작시간, wav_id) 저장용 타임라인 데이터
    wav_definitions = []   # #WAVXX 정의문 저장용
    global_note_counter = 1 # 전체 키음 카운터 (36진수 ID 생성용)
    
    # --- MIDI 속성 기반 중복 관리 캐시 ---
    midi_note_cache = {}

    # 기준 BPM 설정
    try:
        first_midi_path = os.path.join(MIDI_DIR, midi_files[0])
        first_midi = pretty_midi.PrettyMIDI(first_midi_path)
        bpm = first_midi.get_tempo_changes()[1][0]
    except Exception:
        bpm = 120.0

    print(f"작업을 시작합니다... (기준 BPM: {bpm:.2f})")

    for m_file in midi_files:
        base_name = os.path.splitext(m_file)[0]
        wav_path = os.path.join(WAV_DIR, base_name + ".wav")
        midi_path = os.path.join(MIDI_DIR, m_file)

        if not os.path.exists(wav_path):
            print(f"경고: {wav_path} 파일을 찾을 수 없어 건너뜁니다.")
            continue

        audio = AudioSegment.from_wav(wav_path)
        midi_data = pretty_midi.PrettyMIDI(midi_path)

        local_idx = 1 

        for instrument in midi_data.instruments:
            notes = sorted(instrument.notes, key=lambda x: x.start)
            
            for note in notes:
                duration_ms = int(round((note.end - note.start) * 1000))
                note_key = (base_name, note.pitch, duration_ms, note.velocity)

                if note_key in midi_note_cache:
                    wav_id, _ = midi_note_cache[note_key]
                else:
                    if global_note_counter > 1295:
                        print("BMS ID 한도(1295개)를 초과했습니다!")
                        break

                    start_ms = int(note.start * 1000)
                    end_ms = int(note.end * 1000)
                    
                    if end_ms - start_ms < 50:
                        end_ms = start_ms + 50
                    
                    extract = audio[start_ms:end_ms]
                    
                    fade_time = min(len(extract) // 4, 50)
                    if len(extract) > 10:
                        extract = extract.fade_out(fade_time)

                    wav_id = int_to_36(global_note_counter)
                    wave_filename = f"{base_name}-{local_idx:03d}.wav"
                    save_path = os.path.join(OUTPUT_DIR, wave_filename)
                    
                    extract.export(save_path, format="wav")

                    wav_definitions.append(f"#WAV{wav_id} {wave_filename}")
                    midi_note_cache[note_key] = (wav_id, wave_filename)
                    
                    global_note_counter += 1
                    local_idx += 1

                all_notes.append((note.start, wav_id))

    # --- 박자 세분화 개선 로직 ---
    all_notes.sort()
    measure_data = {}
    
    seconds_per_measure = (60.0 / bpm) * 4
    
    # RESOLUTION을 192로 유지하되, 계산 시 부동 소수점 오차를 최소화하기 위해 
    # 정밀한 위치 계산을 수행합니다. 192는 2, 3, 4, 6, 8, 12, 16, 24, 32 등으로 나누어 떨어집니다.
    RESOLUTION = 192 

    for start_time, wav_id in all_notes:
        # 소수점 오차 보정을 위해 아주 작은 값을 더해 마디 번호를 계산
        measure_num = int((start_time / seconds_per_measure) + 1e-6)
        
        # 마디 내에서의 절대적 위치(0.0 ~ 1.0)
        pos_in_measure = (start_time / seconds_per_measure) - measure_num
        
        # 음수 값이 나오지 않도록 보정 (부동 소수점 오차 대응)
        if pos_in_measure < 0: pos_in_measure = 0
        
        # 박자 위치 계산: RESOLUTION 내에서 가장 가까운 정수 위치를 찾음
        # 1/3, 1/6 계열도 RESOLUTION이 3의 배수(192 = 3 * 64)이므로 정확히 배치 가능
        rel_pos = int(round(pos_in_measure * RESOLUTION))
        
        # 계산된 위치가 RESOLUTION 범위를 벗어나면 다음 마디의 0번으로 보정
        if rel_pos >= RESOLUTION:
            rel_pos = 0
            measure_num += 1

        if measure_num not in measure_data:
            measure_data[measure_num] = {}
        if rel_pos not in measure_data[measure_num]:
            measure_data[measure_num][rel_pos] = []
        measure_data[measure_num][rel_pos].append(wav_id)

    # --- BMS 내용 구성 ---
    bms_content = [
        f"#TITLE Combined_Project", 
        f"#ARTIST Multi_MIDI_Export",
        f"#PLAYER 1", 
        f"#BPM {bpm:.2f}", 
        f"#LNTYPE 1", 
        ""
    ]
    bms_content.extend(wav_definitions)
    bms_content.append("")

    for m in sorted(measure_data.keys()):
        # 해당 마디의 레이어 수 계산
        if not measure_data[m]: continue
        max_layers = max(len(ids) for ids in measure_data[m].values())
        
        for layer in range(max_layers):
            data_seq = ["00"] * RESOLUTION
            for pos, wav_ids in measure_data[m].items():
                if layer < len(wav_ids):
                    data_seq[pos] = wav_ids[layer]
            
            # 마디 데이터 출력 (채널 01: 배경음)
            bms_content.append(f"#{m:03d}01:{''.join(data_seq)}")

    bms_file_path = os.path.join(OUTPUT_DIR, "combined.bms")
    try:
        with open(bms_file_path, "w", encoding="cp949", errors="replace") as f:
            f.write("\n".join(bms_content))
    except Exception:
        with open(bms_file_path, "w", encoding="utf-8", errors="replace") as f:
            f.write("\n".join(bms_content))

    print(f"\n작업이 성공적으로 완료되었습니다!")
    print(f"박자 세분화 보정 완료 (RESOLUTION: {RESOLUTION})")
    print(f"고유 키음: {len(midi_note_cache)}개 / 총 노트: {len(all_notes)}개")
    print(f"저장 위치: {OUTPUT_DIR}")

if __name__ == "__main__":
    process_combined_bms()