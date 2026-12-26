/* Cold start only. The .262 TSA uses the record stride as the copy count,
 * even though the source begins after its two-byte header. Redirect the stock
 * loader to per-record scratch, then commit only the bytes belonging to both
 * this record and this ELF object. Never edit an Android file or chip config. */
struct cfg_abi { u8 tag, clear, capacity, stride; };
static const struct cfg_abi abi[] = {
#include "config-abi.inc"
};
#define CFG_COUNT (sizeof(abi)/sizeof(abi[0]))
static void *cfg_tsa;
static const u8 *cfg_input;
static unsigned int cfg_loads;

static void cfg_require(bool ok)
{
	if (!ok) {
		fputs("Unexpected cold configuration ABI\n",stderr);
		exit(5);
	}
}

void ConfigInit(u8 *args)
{
	u8 table[CFG_COUNT][12], scratch[CFG_COUNT][256] = {0};
	u8 saved[4096];
	unsigned int length=0, loaded=0;
	const u8 *items[256]={0}, *orig=read_ptr(args), *f=cfg_input;
	u8 *head, *dest[CFG_COUNT];
	unsigned int off=64;
	void (*load)(void *)=sym(cfg_tsa,"ConfigInit");
	int (*get)(void *,unsigned int *)=sym(cfg_tsa,"GetConfig");

	memcpy(&head,args+16,sizeof(head));
	cfg_require(!cfg_loads++ && orig==sym(cfg_tsa,"gpstCfg") && args[8]==CFG_COUNT &&
	            head==sym(cfg_tsa,"gstCfgHeadBakNcln") && !get(saved,&length) &&
	            length==3336 && !memcmp(saved,f,length) && f[61]==83 && !(f[58]&1));
	for (unsigned int j=0;j<f[61];j++) {
		cfg_require(off+2<=length-4 && f[off]>=2 && off+f[off]<=length-4 && !items[f[off+1]]);
		items[f[off+1]]=f+off;
		off+=f[off];
	}
	cfg_require(off==length-4);
	memcpy(table,orig,sizeof(table));
	for (unsigned int i=0;i<CFG_COUNT;i++) {
		const struct cfg_abi *a=abi+i;
		const u8 *item=items[a->tag];
		u8 *row=scratch[i];
		memcpy(&dest[i],table[i]+4,sizeof(dest[i]));
		cfg_require(a->tag==table[i][0] && a->clear==table[i][1] &&
		            (item ? item[0] : 0)==a->stride && !!dest[i]==!!a->capacity);
		if (dest[i]) memcpy(table[i]+4,&row,sizeof(row));
	}
	const void *redirect=table;
	memcpy(args,&redirect,sizeof(redirect));
	load(args);
	memcpy(args,&orig,sizeof(orig));
	cfg_require(!memcmp(head,f,64));
	for (unsigned int i=0;i<CFG_COUNT;i++) {
		const struct cfg_abi *a=abi+i;
		const u8 *item=items[a->tag];
		if (!dest[i]) continue;
		if (item) {
			unsigned int count=item[0]-2;
			if (count>a->capacity) count=a->capacity;
			cfg_require(!memcmp(scratch[i],item+2,count));
			if (a->tag==0x5c || a->tag==0x6b)
				printf("CONFIG: tag=%02x stride=%u payload=%u capacity=%u copy=%u\n",
				       a->tag,item[0],item[0]-2,a->capacity,count);
			memcpy(dest[i],scratch[i],count);
			if (count<a->capacity) memset(dest[i]+count,0,a->capacity-count);
			loaded++;
		} else {
			memset(dest[i],0,a->capacity);
		}
	}
	cfg_require(loaded==56 && !memcmp(head,f,64));
	printf("CONFIG: original packet, %u records, %u bounded destinations, header retained\n",f[61],loaded);
}

static void check_cold(void)
{
	const u8 *scratch=sym(cfg_tsa,"MJq20dWLt2");
	unsigned int active=*(const u8 *)sym(cfg_tsa,"gboIIrExe");
	unsigned int time=*(const u8 *)sym(cfg_tsa,"gubIIrTime");
	unsigned int count=*(const u8 *)sym(cfg_tsa,"gubIirCntNum");
	printf("CONFIG: cold IIR %u:%u:%u scratch=%u:%u:%u\n",active,time,count,
	       thp_le16(scratch),thp_le16(scratch+2),thp_le16(scratch+4));
	cfg_require(cfg_loads==1 && !active && !time && !count && !memcmp(scratch,(u8[6]){0},6));
}
