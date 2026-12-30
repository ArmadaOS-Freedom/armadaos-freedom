/* Same-device AFE/TSC/TSA decoder. Record input only: the helper has no
 * access to the controller, uinput, or the running graphical session. */
#include <dlfcn.h>
#include <errno.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tsa-report.h"

#define REPORT_MAX 4096U
#define META_SIZE (16U + THP_VERSION_LEN + THP_INFO_MAX)

/* Verified against libgdix_afe.so ioctrl_spi_sync and get_fw_version_info. */
struct afe_spi_xfer { const u8 *tx; u8 *rx; u32 length; };
static u8 meta[META_SIZE];
static const void *(*get_hw_cap)(void);
static int (*tsa_init)(const void *, unsigned int);
static unsigned int hits[2], unexpected_reads, init_calls;
static unsigned int npoints, packed_frames, reports, agreed, suppressed;
static const u8 *(*unpack)(const void *, unsigned int);
static struct wuji_slots slots;
static struct wuji_point points[WUJI_MT_SLOTS];
static u32 sequence;

void GdixLogPrint(const char *name, int level, const char *format, ...)
{
	static unsigned int messages;
	va_list ap;

	if (level > 2 || (sequence > 3 && !strcmp(name,"ParseFramedataThp4") &&
	                  !strcmp(format,"not support pack type %x")) || messages++ >= 140)
		return;
	fprintf(stderr,"TSA[%u] %s: ",sequence,name);
	va_start(ap,format);
	vfprintf(stderr,format,ap);
	va_end(ap);
	fputc('\n',stderr);
}

/* Transport replacement for the isolated lab, never a hardware driver. */
int ioctrl_spi_sync(struct afe_spi_xfer *xf, int n)
{
	static const u8 ident[] = {0xf1,0,1,0,0x14,0xff,0xff,0xff};
	static const u8 caps[] = {0xf1,0,1,0,0x70,0xff,0xff,0xff};

	if (n == 1 && xf && xf->tx && xf->rx) {
		if (xf->length == THP_SPI_PREFIX + THP_VERSION_LEN &&
		    !memcmp(xf->tx, ident, sizeof(ident))) {
			memset(xf->rx, 0, THP_SPI_PREFIX);
			memcpy(xf->rx+THP_SPI_PREFIX, meta+16, THP_VERSION_LEN);
			hits[0]++;
			return 0;
		}
		if (xf->length == THP_SPI_PREFIX + THP_INFO_MAX &&
		    !memcmp(xf->tx, caps, sizeof(caps))) {
			memset(xf->rx, 0, THP_SPI_PREFIX);
			memcpy(xf->rx+THP_SPI_PREFIX, meta+16+THP_VERSION_LEN, THP_INFO_MAX);
			hits[1]++;
			return 0;
		}
	}
	unexpected_reads++;
	return -ENODEV;
}

static int cap_item(const u8 *p, size_t n, unsigned int tag, const u8 **body, size_t *count)
{
	size_t j;
	bool found = false;

	if (n < 16 || n > THP_INFO_MAX || p[3] != 2 || !thp_sum16(p,n))
		return -1;
	for (j=12; j < n-2; j += p[j]) {
		if (p[j] < 4 || p[j] > n-2-j)
			return -1;
		if ((thp_le32(p+j)>>20) == tag) {
			if (found)
				return -1;
			*body = p+j+4;
			*count = p[j]-4;
			found = true;
		}
	}
	return found ? 0 : -1;
}

static bool valid_capability_inputs(void)
{
	const u8 *info = meta+16+THP_VERSION_LEN, *tables, *geometry;
	struct thp_info regs;
	size_t count, len, off = 0, i;

	if (thp_le32(meta) || thp_le32(meta+4) != THP_VERSION_LEN+THP_INFO_MAX ||
	    !thp_version_valid(meta+16,THP_VERSION_LEN) ||
	    !thp_parse_info(info,THP_INFO_MAX,&regs) || regs.frame != 0x10474 ||
	    cap_item(info, thp_le16(info), 0x14, &geometry, &len) || len != 4 ||
	    geometry[0] != 28 || geometry[1] != 44 ||
	    cap_item(info, thp_le16(info), 0xb4, &tables, &count))
		return false;
	for (i=0; i<5; i++) {
		size_t m;

		if (off >= count)
			return false;
		m = tables[off++];
		if (m > 8 || m*2 > count-off)
			return false;
		if (i < 2 && m != 4)
			return false;
		off += m*2;
	}
	return off == count;
}

static int checked_init(const void *data, unsigned int len)
{
	const u8 *p = data;
	u32 stage = init_calls + 1;
	bool stock_cfg = false, version = false, uid_field = false, product = false;
	bool first_item = true;
	bool end_seen = false;

	if (init_calls >= 3 || !p || len > 4096)
		return 4;
	while (len) {
		u32 tag, size;

		if (len < 8)
			return 4;
		tag = thp_le32(p);
		size = thp_le32(p+4);
		p += 8;
		len -= 8;
		if (size > len || (first_item && tag != 0x01000000U))
			return 4;
		first_item = false;
		if (tag == 0x01000000U && (size != 2 || thp_le16(p) != stage))
			return 4;
		if (tag == 0x01000001U) {
			if (size != 2 || size != len || thp_le16(p) != stage)
				return 4;
			end_seen = true;
		}
		if (tag == 0x100003ecU)
			version = size == sizeof("1.0.2.4") && !memcmp(p,"1.0.2.4",size);
		if (tag == 0x100003eeU)
			product = size == sizeof("9976N") && !memcmp(p,meta+26,size);
		if (tag == 0x080003f4U) {
			if (size != 16 || memcmp(p,(const u8[16]){0},16))
				return 4;
			uid_field = true;
		}
		if (tag == 0x08000bb8U)
			stock_cfg = size == 3336 && !memcmp(p,"9976N",5) && !memcmp(p+8,"TIANMA",6) && !memcmp(p+20,"WUJI",4);
		p += size;
		len -= size;
	}
	if (!end_seen || (stage == 3) != stock_cfg || (stage == 1) != version ||
	    (stage == 1) != product || (stage == 1) != uid_field)
		return 4;
	if (stage == 1)
		puts("Offline AFE: product 9976N from version record; sensor UID unavailable; no flash access");
	printf("Stock TSC init stage %u: checked packet\n", stage);
	init_calls++;
	return 0;
}

static int forward_init(const void *data, unsigned int len)
{
	if (checked_init(data,len))
		return 4;
	return tsa_init(data,len);
}

/* The replay callback also receives the much larger frame dump. Decode only
 * the returned report and compare the stock TSC's slot array before emitting. */
static int check_report(const void *report, unsigned int len)
{
	const u8 *stock;
	unsigned int i;
	int r;
	struct input_event events[WUJI_MT_MAX_EVENTS];

	if (!report || !len || len > REPORT_MAX)
		return -1;
	r = tsa_fingers(report,len,points);
	if (r < 0)
		return -1;
	stock = unpack(report,len);
	if (!stock || thp_le32(stock+0x1e8) != (unsigned int)r)
		return -1;
	for (i=0;i<WUJI_MT_SLOTS;i++) {
		const u8 *rec = stock + 44*i;
		if (!!rec[5] != points[i].active || (points[i].active &&
		    (thp_le32(rec+8) != points[i].x || thp_le32(rec+12) != points[i].y)))
			return -1;
	}
	int count=wuji_mt_frame(&slots,points,events);
	if (count < 0 || count>WUJI_MT_MAX_EVENTS)
		return -1;
#ifdef BOUNDED_CONFIG
	printf("MT %u",sequence);
	for (int k=0;k<count;k++)
		printf(" %u:%u:%d",events[k].type,events[k].code,events[k].value);
	puts("");
#endif
	npoints = (unsigned int)r;
	agreed++;
	return 0;
}

static bool frame_is_valid(const u8 *p, unsigned int n)
{
	unsigned int i, off=THP_FRAME_HEAD, sum=0;
	static const unsigned int types[] = {1,2,10,20,30,40,52};
	static const unsigned int sizes[] = {34,136,2488,170,400,124,28};

	if (n != 3402 || !thp_frame_complete(p,n) || p[0] != 0x80 || p[10] != 7)
		return false;
	for (i=0;i<7;i++) {
		if (off+sizes[i] > n-6 || thp_le16(p+off) != sizes[i] || thp_le16(p+off+2) != types[i])
			return false;
		off += sizes[i];
	}
	for (i=0;i<n-4;i+=2)
		sum += thp_le16(p+i);
	return off == n-6 && sum == thp_le32(p+n-4);
}

static bool cfg_valid(const u8 *data, size_t len)
{
	u32 sum = 0;
	size_t i;

	if (len != 3336 || memcmp(data,"9976N",5) || memcmp(data+8,"TIANMA",6) ||
	    memcmp(data+20,"WUJI",4) || thp_le16(data+59) != len-64 || !thp_sum16(data,64) ||
	    memcmp(data+30,meta+16+THP_VERSION_LEN+16,5))
		return false;
	for (i=64;i<len-4;i+=2)
		sum += thp_le16(data+i);
	return sum == thp_le32(data+len-4);
}

static void *sym(void *lib, const char *name)
{
	void *p = dlsym(lib,name);

	if (!p) {
		fprintf(stderr,"Missing %s: %s\n",name,dlerror());
		exit(2);
	}
	return p;
}

/* Observe the exported processing stages without changing the controller or TSA
 * state. Layout of gstApp: AppExecute; frame header: ParseFramedataThp4. */
static const u8 *read_ptr(const u8 *field)
{
	const u8 *p;
	memcpy(&p,field,sizeof(p));
	return p;
}

#ifdef BOUNDED_CONFIG
#include "bounded-config.h"
#endif

static void describe_grid(const char *label, const u8 *grid, unsigned int size)
{
	unsigned int low=65535, high=0, total=0;
	if (!grid) {
		printf(" %s=null",label);
		return;
	}
	for (unsigned int i=0;i<size;i++) {
		unsigned int d=thp_le16(grid+2*i);
		if (d<low) low=d;
		if (d>high) high=d;
		total+=d;
	}
	printf(" %s=%u:%u:%u",label,low,high,total);
}

#ifdef TRACE_BASE
static void *observed;
static void trace_reference(const char *name, const char *side)
{
	const u8 *c = sym(observed,"gstCommon");
	const u8 *ref = read_ptr(c+139);
	const u8 *ru = sym(observed,"gstRefUpdateModule");
	const u8 *rc = sym(observed,"gstRefUpdateCfg");
	const u8 *ro = sym(observed,"gstRefdataOutput");
	if (!ref || thp_le16(c+419)!=1232) return;
	if (!strcmp(name,"Gaz1lJ3tj2") || !strcmp(name,"AppExecute")) {
		const u8 *tmp = sym(observed,"MJq20dWLt2");
		const u8 *d = sym(observed,"gstRawdataDenoiseCfg");
		printf("IIR %u %s %s state=%u:%u:%u",sequence,name,side,
		       *(const u8 *)sym(observed,"gboIIrExe"),*(const u8 *)sym(observed,"gubIIrTime"),
		       *(const u8 *)sym(observed,"gubIirCntNum"));
		describe_grid("tmp",tmp,1232);
		printf(" first=%u mid=%u denoise=%02x:%02x:%02x:%02x\n",thp_le16(tmp),thp_le16(tmp+2*594),d[0],d[1],d[2],d[3]);
	}
	printf("BASE %u %s %s",sequence,name,side);
	describe_grid("ref",ref,1232);
	printf(" first=%u mid=%u type=%u cnt=%u upd=%u:%u:%u cfg=%02x c=%u:%u:%u:%u\n",
	       thp_le16(ref),thp_le16(ref+2*594),((unsigned char (*)(void))sym(observed,"GetMutualRefUpdateType"))(),
	       ((unsigned char (*)(void))sym(observed,"GetMutualRefUpdateCnt"))(),ru[3],ro[22],ro[24],rc[0],c[2],c[6],c[11],c[426]);
}

/* Instrument only the isolated Bionic replay. Resolve the actual functions on
 * the library handle and forward the exact arguments and return registers. */
#define OBSERVE(fn) \
uintptr_t fn(uintptr_t arg) { \
	static uintptr_t (*real)(uintptr_t); \
	if (!real) real=sym(observed,#fn); \
	if (sequence>=10 && sequence<=24) trace_reference(#fn,"in"); \
	uintptr_t ret=real(arg); \
	if (sequence>=10 && sequence<=24) trace_reference(#fn,"out"); \
	return ret; \
}
OBSERVE(AppExecute)
OBSERVE(RefUpdatePanelMutual)
OBSERVE(UlXul357o00z)
OBSERVE(RG9Jl641Tepe)
OBSERVE(RefUpdateTRx)
OBSERVE(QuickRefUpdate)
OBSERVE(Gaz1lJ3tj2)
#endif


/* TB324ZC Tianma profile: the vendor edge/grip blanket filter drops
 * deliberate taps at the outer electrodes. Use its disabled mode and
 * retain the stock region, water, large-contact and tracking stages.
 * This helper is loaded only with the hash-pinned Wuji stock libraries. */
static void (*stock_edge_filter)(void);
static u8 *wuji_edge_state;

void EdgeResFun(void)
{
    if (!stock_edge_filter || !wuji_edge_state)
        abort();
    const u8 saved = wuji_edge_state[0x24];
    wuji_edge_state[0x24] = 0;
    stock_edge_filter();
    wuji_edge_state[0x24] = saved;
}

static void trace_stages(void *tsa, const u8 *wire, unsigned int returned)
{
	const u8 *app = sym(tsa,"gstApp"), *cfg = sym(tsa,"gstTouchPannelCfg");
	const u8 *header = ((const u8 *(*)(void))sym(tsa,"GetFrameReportInfo"))();
	const u8 *diff = sym(tsa,"gswDiffDataBake"), *common = sym(tsa,"gstCommon");
	const u8 *norm = sym(tsa,"gstNormalize");
	unsigned int done = thp_le16(app+2), count = thp_le16(app+4);
	int lo = 32767, hi = -32768;

	if (sequence == 2 || sequence == 10) {
		void *const *table;
		memcpy(&table,app+16,sizeof(table));
		printf("TSA panel=%u:%u slots=%u transform=%u\n",thp_le16(cfg),thp_le16(cfg+2),
		       cfg[20],*(const u8 *)sym(tsa,"gstCoordTranCfg") & 7);
		for (unsigned int i=0; table && i<count && i<80; i++) {
			Dl_info entry = {0};
			dladdr(table[i],&entry);
			printf("PIPE %u %u %s\n",sequence,i,entry.dli_sname ? entry.dli_sname : "-");
		}
	}
	if (thp_le16(common+419)==28*44 && common[425]==72 && common[2]) {
		printf("GRID %u",sequence);
		describe_grid("wire",wire+198,1232);
		describe_grid("raw",read_ptr(common+147),1232);
		describe_grid("ref",read_ptr(common+139),1232);
		describe_grid("iir",read_ptr(common+187),1232);
		describe_grid("self",read_ptr(common+131),72);
		describe_grid("selfRef",read_ptr(common+115),72);
		printf(" diff0=%d diff594=%d\n",(int16_t)thp_le16(diff),(int16_t)thp_le16(diff+2*594));
	}
	for (unsigned int i=0;i<28*44;i++) {
		int d = (int16_t)thp_le16(diff+i*2);
		if (d < lo) lo=d;
		if (d > hi) hi=d;
	}
	printf("STAGE %u fw=%u:%u app=%u/%u diff=%d:%d freq=%u:%u norm=%u ready=%u areas=%u large=%u suspend=%u returned=%u\n",
	       sequence,thp_le16(header+4),header[1],done,count,lo,hi,header[8],
	       ((const u8 *)sym(tsa,"gstFreqHop"))[0x70],norm[15],common[2],
	       *(const u8 *)sym(tsa,"gubAreaNum"),common[6],*(const u8 *)sym(tsa,"gubSuspendSta"),returned);
}

static void *library(const char *name)
{
	void *p = dlopen(name,RTLD_NOW|RTLD_LOCAL);

	if (!p) {
		fprintf(stderr,"dlopen %s: %s\n",name,dlerror());
		exit(2);
	}
	return p;
}

int main(int argc, char **argv)
{
	u8 hdr[16], wire[THP_FRAME_MAX+8], out[REPORT_MAX];
	static u8 config[11420], frame_dump[0x40000];
	void *afe, *tsc, *tsa;
	void *data, *fn;
	FILE *f, *cfg;
	unsigned int frames=0, rejected=0, peak=0, nonzero=0, first_request=0, requests=0, checked;
	int (*process)(void *, unsigned int), (*report)(void *, unsigned int *), (*get_requests)(void *);
	unsigned int (*request_count)(void);
	int (*pack_frame)(void *, unsigned int *);
	u8 pending[32*40];
	bool did_touch = false, released = false, cap_only, trace_only;
	int r;

	bool stream=false, native_stream=false;
	unsigned int last_sensor=0, first_region=0, last_region=0;
	setvbuf(stdout,NULL,_IONBF,0);
#if defined(BOUNDED_CONFIG) && !defined(TRACE_BASE) && !defined(CONTROL_COLD_IIR)
	if (argc == 3 && !strcmp(argv[1], "-")) {
		native_stream = !strcmp(argv[2], "native-stream");
		stream = native_stream || !strcmp(argv[2], "stream");
	}
#endif
	if (argc != 3 || (!stream && strcmp(argv[2],"replay") && strcmp(argv[2],"pack-only") &&
	                  strcmp(argv[2],"trace-replay")))
		return 2;
	cap_only = !strcmp(argv[2],"pack-only");
	trace_only = !strcmp(argv[2],"trace-replay");
	f = stream ? stdin : fopen(argv[1],"rb");
	if (!f || fread(meta,1,sizeof(meta),f) != sizeof(meta) || !valid_capability_inputs()) {
		fprintf(stderr,"Not the captured 28x44 GT9976N V2 metadata\n");
		return 2;
	}
	cfg = fopen("/work/private-root/vendor/firmware/goodix_config.bin","rb");
	if (!cfg || fread(config,1,sizeof(config),cfg) != sizeof(config) || fgetc(cfg) != EOF ||
	    thp_le32(config) != sizeof(config) || thp_le32(config+66) != 84 || thp_le32(config+70) != 3336 ||
	    !cfg_valid(config+84,3336)) {
		fprintf(stderr,"Backup configuration does not match captured config ID/version\n");
		return 2;
	}
	fclose(cfg);

	afe = library("libgdix_afe.so");
	if (((int (*)(void *))sym(afe,"get_fw_version_info"))(sym(afe,"fw_version")) ||
	    ((int (*)(void *))sym(afe,"init_fw_info"))(sym(afe,"fw_info")) ||
	    hits[0] != 1 || hits[1] != 1 || unexpected_reads) {
		fprintf(stderr,"AFE did not consume exactly the two captured reads: %u/%u, other %u\n",hits[0],hits[1],unexpected_reads);
		return 3;
	}
	/* vendor_open_project+0x178 formats fw_version[10] into afe_info+32.
	 * Supply just the measured product field, not that updater entry point. */
	if (memcmp(meta+26,"9976N",sizeof("9976N")))
		return 3;
	memcpy((u8 *)sym(afe,"afe_info")+32,meta+26,sizeof("9976N"));
	((void (*)(void))sym(afe,"init_hw_cap"))();
	get_hw_cap = sym(afe,"thp_afe_get_hw_cap");
	printf("Stock AFE: TX %u RX %u, raw version and capability records accepted\n",
	       thp_le16(get_hw_cap()),thp_le16((const u8 *)get_hw_cap()+2));
	if (thp_le16(get_hw_cap()) != 28 || thp_le16((const u8 *)get_hw_cap()+2) != 44)
		return 3;

	tsc = library("libgdix_tsc.so");
	tsa = library("libgdix_tsa.so");
#ifdef TRACE_BASE
	observed = tsa;
#endif
#ifdef BOUNDED_CONFIG
	cfg_tsa = tsa;
	cfg_input = config+84;
#endif
	tsa_init = sym(tsa,"TsaInit");
	/* Only the original TSC packers' accessors. Do not open the AFE project:
	 * vendor_open_project also invokes the firmware updater. */
	data = sym(tsc,"afe_lib");
	fn = sym(afe,"thp_afe_get_info");
	memcpy((u8 *)data+112,&fn,sizeof(fn));
	fn = sym(afe,"thp_afe_get_hw_cap");
	memcpy((u8 *)data+120,&fn,sizeof(fn));
	data = sym(tsc,"tsa_lib");
	int (*send_init)(const void *, unsigned int) = cap_only ? checked_init : forward_init;
	memcpy((u8 *)data+64,&send_init,sizeof(send_init));

	int (*set_callback)(void *) = sym(tsa,"TsaSetReplayDataCallbackFunc");
	if (set_callback(sym(tsc,"tsa_replay_data_cb")) ||
	    ((int (*)(void *))sym(tsa,"TsaSetSysTimeCallbackFunc"))(sym(tsc,"get_sys_time_cb")) ||
	    ((int (*)(void))sym(tsc,"tsa_version_init"))() || init_calls != 1 ||
	    ((int (*)(void))sym(tsc,"tsa_afecap_init"))() ||
	    ((int (*)(const void *,unsigned int))sym(tsc,"tsa_config_send"))(config+84,3336) || init_calls != 3)
		return 4;
	puts("Initialization packets accepted");
	if (cap_only)
		return 0;

#ifdef BOUNDED_CONFIG
	check_cold();
#endif
#ifdef CONTROL_COLD_IIR
	/* One-variable control in the private replay only. No frame is changed. */
	u8 *active = sym(tsa,"gboIIrExe");
	if (*active != 7 || active != (u8 *)sym(tsa,"gstRefUpdateCfg")+11 ||
	    *active != config[84+1146+2+11])
		return 5;
	puts("CONTROL: offline only, gboIIrExe 7 -> 0 before first frame");
	*active = 0;
#endif
	stock_edge_filter = sym(tsa,"EdgeResFun");
    wuji_edge_state = sym(tsa,"gstEdgeRes");
    process = sym(tsa,"TsaProcessingFrame");
	report = sym(tsa,"TsaGetReportInfo");
	request_count = sym(tsa,"TsaGetRequestNum");
	get_requests = sym(tsa,"TsaGetRequest");
	pack_frame = sym(tsa,"TsaGetFrameData");
	unpack = sym(tsc,"tsa_pointer_info_unpack");
	while ((checked=fread(hdr,1,sizeof(hdr),f)) != 0) {
		unsigned int i, size=sizeof(out), n=thp_le32(hdr+4), seq=thp_le32(hdr);

		if (checked != sizeof(hdr) || n > THP_FRAME_MAX || seq <= sequence ||
		    fread(wire,1,n,f) != n || !frame_is_valid(wire,n)) {
			fprintf(stderr,"Invalid or incomplete capture record %u\n",seq);
			return 6;
		}
		if (stream) {
			unsigned int sensor=thp_le16(wire+1);
			if (sequence && (seq!=sequence+1 || sensor!=((last_sensor+1)&0xffff))) {
				fprintf(stderr,"Stream gap before %u (sensor %u)\n",seq,sensor);
				return 6;
			}
			last_sensor=sensor;
		}
		memset(wire+n,0,8);
		sequence = seq;
		r = process(wire,n);
		{
			unsigned int count = request_count();

			if (count > 32 || (count && get_requests(pending)))
				return 8;
			if (!first_request && count)
				first_request = seq;
			for (i=0;i<count;i++) {
				const u8 *entry = pending+40*i;
				u32 kind = thp_le32(entry);
				unsigned int size = thp_le16(entry+4);

				if (native_stream && kind == 1 && size == 7 &&
				    !entry[6] && !entry[7] && entry[8] == 5 &&
				    entry[9] == 0x9c &&
				    (entry[10] == 0 || entry[10] == 1 || entry[10] == 3) &&
				    thp_sum16(entry + 6, size)) {
					if (!first_region)
						first_region = seq;
					last_region = seq;
					printf("REGION %u %u\n", seq, entry[10]);
				} else if (requests++ < 24) {
					printf("REQUEST %u kind=%" PRIu32 " bytes=%u command=0x%02x (not sent)\n",
					       seq,kind,size,kind == 1 && size >= 4 && size <= 34 ? entry[9] : 0);
				}
			}
		}
		/* The first 0x9c can change the reported frequency before TSA is ready. */
		if (native_stream && first_region && (r == 0 || r == 4)) {
			const u8 *app = sym(tsa, "gstApp"), *common = sym(tsa, "gstCommon");
			const u8 *head = ((const u8 *(*)(void))sym(tsa, "GetFrameReportInfo"))();
			const u8 *freq = sym(tsa, "gstFreqHop");
			bool starting = !frames && seq - first_region <= 64 &&
				(r || thp_le16(app + 2) != 64 || thp_le16(app + 4) != 64 || !common[2]);
			bool switching = frames && seq - last_region <= 16 && head &&
				(r || head[8] != freq[0x70]);

			if ((starting || switching) && head && head[1] == 2 &&
			    thp_le16(head + 4) == last_sensor) {
				printf("WAIT %u\n", seq);
				continue;
			}
		}
		if (stream && r==4 && !frames && rejected<8) {
			const u8 *app=sym(tsa,"gstApp"), *common=sym(tsa,"gstCommon");
			const u8 *head=((const u8 *(*)(void))sym(tsa,"GetFrameReportInfo"))();
			if (thp_le16(app+2)!=5 || thp_le16(app+4)!=64 || common[2] ||
			    !head || head[1]!=2 || thp_le16(head+4)!=last_sensor)
				return 7;
			printf("WARM %u status=4 stage=5/64 ready=0\n",seq);
			rejected++;
			continue;
		}
		if (r) {
			if (trace_only && rejected < 8)
				trace_stages(tsa,wire,0);
			rejected++;
			if (rejected <= 8)
				fprintf(stderr,"TsaProcessingFrame failed at %u: %d\n",seq,r);
			if (!trace_only)
				return 7;
			continue;
		}
		if (stream && !frames) {
			const u8 *app=sym(tsa,"gstApp"), *common=sym(tsa,"gstCommon");
			if (thp_le16(app+2)!=64 || thp_le16(app+4)!=64 || !common[2])
				return 7;
			puts("STREAM: ready");
		}
		unsigned int dump_size = sizeof(frame_dump);
		if (pack_frame(frame_dump,&dump_size) || !dump_size || dump_size > sizeof(frame_dump)) {
			fprintf(stderr,"TSA frame pack failed at %u: len=%u\n",seq,dump_size);
			return 8;
		}
		packed_frames++;
		memset(out,0,sizeof(out));
		r = report(out,&size);
		if (!stream && r == 4 && size && size <= sizeof(out)) {
			/* Idle mode may suppress unchanged coordinates. Keep existing slots. */
			suppressed++;
			frames++;
			continue;
		}
		if (r != 0 || check_report(out,size)) {
			fprintf(stderr,"TSA report failed or differs from stock TSC at %u: rc=%d len=%u\n",seq,r,size);
			return 8;
		}
		reports++;
		if (trace_only)
			trace_stages(tsa,wire,npoints);
		if (npoints > peak)
			peak = npoints;
		if (npoints) {
			printf("CONTACT %u %u",seq,npoints);
			for (i=0;i<WUJI_MT_SLOTS;i++)
				if (points[i].active)
					printf(" %u:%u:%u",i,points[i].x,points[i].y);
			puts("");
			nonzero++;
		} else if (did_touch) {
			printf("RELEASE %u\n",seq);
			released = true;
		}
		did_touch = npoints != 0;
		frames++;
	}
	if (ferror(f) || !(frames+rejected) || unexpected_reads)
		return 6;
	fclose(f);
	printf("Packed frames=%u report buffers=%u TSC agreed=%u SPI unmatched=%u idle skipped=%u\n",
	       packed_frames,reports,agreed,unexpected_reads,suppressed);
	printf("Replay: accepted=%u rejected=%u positive=%u peak=%u release=%u requests=%u firstRequest=%u (not sent)\n",
	       frames,rejected,nonzero,peak,released,requests,first_request);
	if (stream)
		return frames && frames==agreed && !did_touch ? 0 : 7;
	return rejected ? 7 : nonzero ? 0 : 9;
}
